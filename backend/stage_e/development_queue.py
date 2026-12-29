"""One local proposal worker. Originals are immutable and reopening never resends an unknown call."""
from contextlib import contextmanager, ExitStack
import fcntl
from hashlib import sha256
from pathlib import Path
import json
import logging
import os
import queue
import re
import stat
import threading
import time
from typing import NamedTuple

from batch2_protocol import Refusal, digest
from .change_proof import EVIDENCE_LIMIT, TRIAL_V1, TRIAL_V2, check_trial_evidence, unique_fields
from .change_set import compile_changes, patches
from .local_author import propose, RepeatedBehavior
from .local_project import _publish
from .local_review import _verified
from .orchestrator import read_json
from .project_jobs import proposal
from .project_sources import MAX_TEXT, read_source
from .proposal_call import inference
from .request_identity import command, Busy
from . import work_order


def serialized(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _decision(host, checkout, data):
    if set(data) != {"record","signature"}:
        raise Refusal("INVALID_TRIAL_REVIEW")
    row = data["record"]
    if (set(row) != {"request","decision","reason","evidence"}
            or row["request"] != checkout or row["decision"] not in ("pass","revise")
            or type(row["reason"]) is not str or not 1 <= len(row["reason"].strip()) <= 640
            or not re.fullmatch("[0-9a-f]{64}", row["evidence"])
            or not _verified(host,serialized(row),bytes.fromhex(data["signature"]))):
        raise Refusal("UNTRUSTED_TRIAL_REVIEW")
    return row


def _stamp(info, limit=8192):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise Refusal("INVALID_TRIAL_REVIEW")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _request_stamp(path, limit=16 * 1024 * 1024):
    try:
        return _stamp(path.lstat(), limit)
    except FileNotFoundError:
        return None


def _evidence(host, path, raw, verdict):
    """Check the exact bytes named in an already authenticated v2 decision."""
    if not re.fullmatch("[0-9a-f]{128}", verdict["signature"]):
        raise Refusal("INVALID_TRIAL_REVIEW")
    before = _request_stamp(path, EVIDENCE_LIMIT)
    if before is None:
        return None, "missing"
    record = verdict["record"]
    try:
        proof = read_source(path.parent, dict(path=path.name, sha256=record["evidence"]), EVIDENCE_LIMIT)
    except FileNotFoundError:
        return None, "missing"
    except Refusal as exc:
        if str(exc) != "SOURCE_CHANGED":
            raise
        return before, "mismatch"
    try:
        check_trial_evidence(raw, record, proof, host.trusted_reviewer)
        if (host.trusted_reviewer["family"].casefold()==work_order.LOCAL_REVIEW
                and json.loads(raw)["protocol"]==work_order.TRIAL):
            from verification.review_context import bind
            bind(path.parent,raw,host.trusted_reviewer,proof)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError, FileNotFoundError):
        return before, "invalid"
    if _request_stamp(path, EVIDENCE_LIMIT) != before:
        return before, "mismatch"
    return before, None


class _Wait(NamedTuple):
    path: Path
    reply: tuple | None
    request: tuple
    evidence: tuple | None
    issue: str | None
    notice: tuple | None = None


def _changed(wait):
    if wait is None:
        return True
    path = wait.path
    try:
        # A reader can lose the request during an interrupted handoff. A
        # response-only watch would then wait forever, even after reconnection.
        if _request_stamp(path.with_suffix(".json")) != wait.request:
            return True
        if wait.notice and any(_request_stamp(path.with_suffix(ext),EVIDENCE_LIMIT)!=stamp
                               for ext,stamp in wait.notice):
            return True
        if wait.issue in ("missing", "mismatch", "invalid"):
            if _request_stamp(path.with_suffix(".evidence"), EVIDENCE_LIMIT) != wait.evidence:
                return True
        limit = work_order.LIMIT if path.suffix==".candidate" else 8192
        return _request_stamp(path, limit) != wait.reply
    except (OSError, Refusal):
        return True  # Inspect under the normal per-goal failure boundary.


def _read_decision(path):
    """Only absent files and unfinished JSON objects are retryable before a verdict."""
    try:
        before = _stamp(path.lstat())
    except FileNotFoundError:
        return None, None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if info.st_nlink == 0 and not os.path.lexists(path):
                return None, None
            opened = _stamp(info)
            raw = stream.read(opened[2])
            after = _stamp(path.lstat())
    except FileNotFoundError:
        if os.path.lexists(path):
            raise Refusal("CHANGED_TRIAL_REVIEW") from None
        return None, None
    for old, new in ((before, opened), (opened, after)):
        if old[:2] != new[:2] or new != old and new[2] <= old[2]:
            raise Refusal("CHANGED_TRIAL_REVIEW")
    if len(raw) != opened[2]:
        raise Refusal("CHANGED_TRIAL_REVIEW")
    try:
        verdict = json.loads(raw.decode(), object_pairs_hook=unique_fields)
    except UnicodeDecodeError as exc:
        # An interrupted UTF-8 character can only occur inside a JSON string.
        if exc.reason == "unexpected end of data" and raw.lstrip().startswith(b"{"):
            try:
                json.loads(raw[:exc.start])
            except json.JSONDecodeError as prefix:
                if prefix.msg.startswith("Unterminated string"):
                    return None, opened
        raise Refusal("INVALID_TRIAL_REVIEW") from None
    except json.JSONDecodeError as exc:
        suffix = exc.doc[exc.pos:]
        if (not exc.doc.strip(" \t\r\n") or exc.doc.lstrip().startswith("{") and
                (not suffix or exc.msg.startswith("Unterminated string")
                 or exc.msg.startswith("Invalid \\u") and re.fullmatch(r"u[0-9a-fA-F]{0,4}", suffix))):
            return None, opened
        raise Refusal("INVALID_TRIAL_REVIEW") from None
    except (ValueError, RecursionError):
        raise Refusal("INVALID_TRIAL_REVIEW") from None
    if after != opened or type(verdict) is not dict:
        raise Refusal("INVALID_TRIAL_REVIEW")
    return verdict, opened


class Queue:
    def __init__(self, manager):
        self.manager = manager
        self.wb, self.host = manager.wb, manager.host
        self.active = self.reviewing = None
        self.scan_lock = threading.Lock()
        self.stopping = threading.Event()
        self.pending = queue.SimpleQueue()
        self.queued = set()
        self.waiting = {}
        self.suspended = set()
        self.lock = threading.RLock()
        self.publish = None

    def _review_notices(self):
        if self.host.trusted_reviewer["family"].casefold()==work_order.LOCAL_REVIEW:
            return work_order.REVIEW_NOTICES+(work_order.RECEIPT_SUFFIX,)
        return (work_order.RECEIPT_SUFFIX,)

    def has_review_notice(self,ref):
        if type(ref) is not str or not re.fullmatch("[a-f0-9]{64}",ref):
            raise Refusal("CHANGED_TRIAL_REVIEW")
        return any(os.path.lexists(self.host.root/"trial-requests"/(ref+ext))
                   for ext in self._review_notices())

    def review_issue(self, gid, checksum):
        """Present only the current wait reason. Never expose private review contents."""
        with self.lock:
            wait = self.waiting.get(gid)
            if wait and wait.path.stem == checksum:
                return wait.issue

    def enqueue(self,gid):
        with self.lock:
            d = self.wb.gdir(gid)
            if gid in self.queued:
                return
            if gid == self.reviewing or os.path.lexists(d/"proposal-1.json") or os.path.lexists(d/"trial-1.json"):
                # Resume saved work in AutoFlow, even if the model is busy on cold start.
                self.waiting[gid] = None
            else:
                self._schedule(gid)

    def _schedule(self,gid):
        self.waiting.pop(gid,None)
        if gid not in self.queued:
            self.queued.add(gid)
            self.pending.put(gid)

    def control(self,gid,action):
        self.manager.mandate(gid)
        d = self.wb.gdir(gid)
        mark = d/"development-paused"
        with self.lock:
            if (d/"development-stop.json").exists():
                raise ValueError("this proposal has been closed")
            if (d/"meta.json").exists():
                raise Busy("change already approved")
            if action == "pause" and not mark.exists():
                _publish(mark,True)
            elif action == "resume" and mark.is_file():
                mark.unlink()
                self.enqueue(gid)
            else:
                raise ValueError("invalid work transition")
        self.publish(dict(goalId=gid))
        return self.host.view(gid)

    @contextmanager
    def serve(self,publish):
        # Only one live queue may claim not-yet-planned goals, including on cold restart.
        lease = os.open(self.wb.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        registry = None
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if getattr(self.manager,"commissioned",False):
                # Keep the registry WAL open for the lifetime of the V9 host. No
                # transaction or cached assignment: each operator still checks live terms.
                registry = self.manager.registry._connect()
                registry.execute("PRAGMA query_only=ON")
                registry.execute("SELECT 1 FROM assignments LIMIT 1").fetchall()
            self.publish = publish
            for path in sorted(self.wb.root.glob("g-*/mandate.json")):
                if not (path.parent/"meta.json").exists():
                    self.enqueue(path.parent.name)
            thread = threading.Thread(target=self._run,name="development-worker")
            thread.start()
            try:
                yield
            finally:
                self.stopping.set()
                self.pending.put(None)
                thread.join()
        finally:
            with self.scan_lock:  # Drain any review in progress before releasing the lease.
                try:
                    if registry is not None:
                        registry.close()
                finally:
                    os.close(lease)

    def scan(self):
        # AutoFlow already watches the inbox. It can verify and publish, never infer.
        with self.scan_lock:
            self._scan()

    def awaiting_replies(self,goals):
        """May a continued project release its worker until the next publication?"""
        with self.lock:
            for gid in goals:
                wait=self.waiting.get(gid)
                # A signed decision awaiting its evidence is parked too. It
                # must not monopolize the only worker or stop another order.
                if (gid in (self.active,self.reviewing) or gid in self.queued or wait is None
                        or _changed(wait)):
                    return False
            return True

    def _scan(self):
        with self.lock:
            if self.stopping.is_set():
                return
            for gid in tuple(self.suspended):
                try:
                    active = self.manager.current(self.manager.mandate(gid))
                except (Refusal,ValueError,OSError,KeyError):
                    logging.debug("Cannot resolve the suspended mandate for %s",gid)
                    continue
                if active:
                    self.suspended.discard(gid)
                    self.enqueue(gid)
            ready = [gid for gid,wait in self.waiting.items() if _changed(wait)]
        for gid in ready:
            with self.lock:
                if self.stopping.is_set():
                    return
                if gid == self.active or gid in self.queued or gid not in self.waiting:
                    continue
                del self.waiting[gid]
                self.reviewing = gid
            needs_draft = False
            try:
                needs_draft = self._process(gid, review_only=True)
            finally:
                with self.lock:
                    self.reviewing = None
                    if needs_draft and not self.stopping.is_set():
                        self._schedule(gid)

    def _run(self):
        while not self.stopping.is_set():
            gid = self.pending.get()
            if not gid or self.stopping.is_set():
                break
            with self.lock:
                self.active = gid
            try:
                self._process(gid, review_only=False)
            finally:
                with self.lock:
                    self.active = None

    def _process(self,gid,*,review_only):
        continuation=getattr(self.manager,"continuation",None)
        if continuation is not None and not continuation.ready(gid):
            return False
        try:
            return self._step(gid,review_only=review_only)
        except Exception as exc:
            logging.warning("Development work stopped for %s (%s)",gid,type(exc).__name__)
            if not self.stopping.is_set() and not (self.wb.gdir(gid)/"development-paused").exists():
                reason = {"BUDGET_EXHAUSTED":"budget", "OUTCOME_UNKNOWN":"unknown", "outcome unknown":"unknown",
                          "PROPOSAL_OUTCOME_UNKNOWN":"unknown", "MISSING_PROPOSAL_RECORD":"unknown",
                          "INACTIVE_MANDATE":"authority"}.get(str(exc))
                self._fail(gid, reason or ("verification" if isinstance(exc,Refusal) else "interrupted"))
        finally:
            self.publish(dict(goalId=gid))

    def _fail(self,gid,reason):
        marker = self.wb.gdir(gid)/"development-stop.json"
        if not marker.exists():
            _publish(marker,dict(reason=reason))

    def _materials(self):
        inventory = self.manager.base["inventory"]
        files, size = {}, 0
        for item in inventory:
            raw = read_source(self.host.project, item, MAX_TEXT)
            size += len(raw)
            if size > 4 * 1024 * 1024 or b"\x00" in raw:
                raise Refusal("SOURCE_LIMIT")
            files[item["path"]] = raw.decode("utf-8")
        return files

    def _ticket(self, mandate, number):
        if (not self.manager.commissioned or mandate.get("reviewProtocol")!=work_order.TRIAL
                or type(number) is not int or number not in (1,2)):
            raise Refusal("INVALID_ENGINEERING_ROUND")
        previous = None
        if number==2:
            signed, plan = self.checked_trial(mandate,1)
            if signed["decision"]!="revise":
                raise Refusal("NO_REVISION_REQUEST")
            previous = dict(request=plan["trial"], decision=plan["decision"], reason=signed["reason"],
                            outputs=digest({j["output"]:j["expected_sha256"] for j in plan["jobs"]}))
        fields = dict(goal=mandate["goal"],round=number,scope=self.host.scope,baseline=self.manager.ref,
                      original=mandate["body"]["text"],author=mandate["team"]["engineering"]["holder"],
                      reviewer=self.host.trusted_reviewer,
                      sources={i["path"]:i["sha256"] for i in self.manager.base["inventory"]})
        return work_order.ticket(fields,self.manager.config["engineer"],digest(mandate),previous,
                                 after_return=mandate.get("afterReturn"))

    def _commission(self, mandate, number, output):
        # Only the exact same request may reappear after an interrupted publication.
        from verification.review_sources import directory, read, parse
        order = self._ticket(mandate,number)
        gid, ref = order["goal"], digest(order)
        folder = self.host.root/"engineering-requests"
        folder.mkdir(mode=0o700,exist_ok=True)
        directory(folder,private=True)
        request = folder/(ref+".json")
        response = request.with_suffix(".candidate")
        with self.lock:
            if not self.manager.current(mandate):
                self.suspended.add(gid)
                return None
            _publish(request,order)
            _publish(self.wb.gdir(gid)/f"order-{number}.json",ref)
            stamp = _request_stamp(request)
            if read(request)!=serialized(order):
                raise Refusal("CHANGED_ENGINEERING_ORDER")
            if not os.path.lexists(response):
                self.waiting[gid]=_Wait(response,None,stamp,None,None)
                return None
        raw=read(response,work_order.LIMIT)
        item=parse(raw)
        if (type(item) is not dict or item.get("round")!=number or type(item["round"]) is not int
                or serialized(item)!=raw):
            raise Refusal("INVALID_ENGINEERING_RESPONSE")
        self._build(mandate,item)
        with self.lock:
            if not self.manager.current(mandate):
                self.suspended.add(gid)
                return None
            _publish(output,self.host.store("proposal",item))
        return item

    def _draft(self, mandate, number, feedback):
        gid = mandate["goal"]
        d = self.wb.gdir(gid)
        output = d/f"proposal-{number}.json"
        started = d/f"requested-{number}.json"
        resuming = os.path.lexists(started)
        if resuming and read_json(started)["mandate"] != digest(mandate):
            raise Refusal("PROPOSAL_OUTCOME_UNKNOWN")
        files = self._materials()
        if not self.manager.current(mandate):
            raise Refusal("INACTIVE_MANDATE")
        if not resuming:
            _publish(started, dict(at=time.time_ns()//1_000_000, mandate=digest(mandate)))
        self.publish(dict(goalId=gid))
        if mandate.get("reviewProtocol")==work_order.TRIAL:
            return self._commission(mandate,number,output)
        try:
            from .proposal_trace import previous_choice
            from .reuse_step import options
            result = propose(mandate["body"]["text"], files, inference(self.manager,mandate,number),
                             feedback=feedback, version=mandate.get("authorVersion", 1),
                             **options(self.manager,mandate,number,live=True),
                             **previous_choice(self.manager,mandate,number,files,feedback))
        except ValueError as exc:
            logging.warning("Unable to validate local proposal for %s (%s)",gid,type(exc).__name__)
            if exc.__context__ is not None and isinstance(exc.__context__,Refusal):
                raise exc.__context__
            self._fail(gid,"unchanged" if isinstance(exc,RepeatedBehavior) else "proposal")
            return None
        if not self.manager.current(mandate):
            raise Refusal("INACTIVE_MANDATE")
        item = dict(round=number, mandate=digest(mandate), result=result)
        _publish(output,self.host.store("proposal",item))
        return item

    def _build(self,mandate,entry):
        base, change = self.manager.base, entry["result"]
        jobs = compile_changes(self.host.project,base["inventory"],change["edits"],limit=self.manager.config["files"])
        plan = dict(**self.host.scope, objective=mandate["body"]["text"].strip(),
                    policy_version=1, lanes=base["lanes"], index_ref=base["index_ref"],
                    source=self.manager.ref, jobs=jobs, owner_goal=mandate["goal"],
                    proposal=digest(["proposal",entry]), acceptance=change["acceptance"])
        patch = patches(self.host.project,base["inventory"],jobs)
        protocol = mandate.get("reviewProtocol", TRIAL_V1)
        if protocol not in (TRIAL_V1, TRIAL_V2, work_order.TRIAL):
            raise Refusal("UNKNOWN_TRIAL_PROTOCOL")
        packet = dict(protocol=protocol, scope=self.host.scope, goal=mandate["goal"],
                      original=mandate["body"]["text"], round=entry["round"], plan=digest(plan),
                      author=mandate["team"]["engineering"]["holder"], baseline=self.manager.ref,
                      reviewer=self.host.trusted_reviewer, understanding=change["understanding"],
                      acceptance=change["acceptance"], rationale=change["rationale"], patch=patch["forward"],
                      outputs={j["output"]:j["expected_sha256"] for j in jobs},
                      sources={i["path"]:i["sha256"] for i in base["inventory"]})
        if protocol==work_order.TRIAL:
            from verification.review_sources import read
            order=self._ticket(mandate,entry["round"])
            ref=digest(order)
            path=self.host.root/"engineering-requests"/(ref+".json")
            stage=self.wb.gdir(mandate["goal"])
            if (read_json(stage/f'order-{entry["round"]}.json')!=ref or read(path)!=serialized(order)
                    or read(path.with_suffix(".candidate"),work_order.LIMIT)!=serialized(entry)):
                raise Refusal("CHANGED_ENGINEERING_RESPONSE")
            packet["submission"]=work_order.check_entry(order,entry,packet)
        return plan, packet

    def _evaluate(self,mandate,entry):
        gid = mandate["goal"]
        plan, packet = self._build(mandate,entry)
        folder = self.host.root / "trial-requests"
        folder.mkdir(0o700,exist_ok=True)
        if folder.is_symlink():
            raise Refusal("INVALID_TRIAL_REVIEW")
        raw = serialized(packet)
        checksum = sha256(raw).hexdigest()
        stage = self.wb.gdir(gid)
        pointer = stage/f'trial-{entry["round"]}.json'
        if os.path.lexists(pointer) and (pointer.is_symlink() or read_json(pointer) != checksum):
            raise Refusal("CHANGED_TRIAL_REVIEW")
        request = folder/(checksum+".json")
        # Only recreate an absent request from the original, validated proposal.
        # Never replace a damaged request or authorize a different candidate.
        if _request_stamp(request) is None:
            _publish(request,packet)
        request_stamp = _request_stamp(request)
        if not request_stamp or read_source(folder,dict(path=request.name,sha256=checksum),len(raw)) != raw:
            raise Refusal("CHANGED_TRIAL_REVIEW")
        _publish(pointer,checksum)
        decision = folder/(checksum+".decision")
        recorded = stage/f'decision-{entry["round"]}.json'
        verdict, stamp = _read_decision(decision)
        evidence_file = decision.with_suffix(".evidence")
        evidence_stamp, issue = None, None
        if verdict is not None:
            signed = _decision(self.host,checksum,verdict)
            if packet["protocol"] in (TRIAL_V2,work_order.TRIAL):
                evidence_stamp, issue = _evidence(self.host, evidence_file, raw, verdict)
        elif stamp is not None:
            issue = "receiving"
        if verdict is None or issue:
            if not work_order.awaiting_trial(stage,entry["round"]):
                raise Refusal("CHANGED_TRIAL_REVIEW")
            notice=None
            if packet["protocol"]==work_order.TRIAL and not getattr(self.manager,"local_text",False):
                notice=tuple((ext,_request_stamp(decision.with_suffix(ext),EVIDENCE_LIMIT))
                             for ext in self._review_notices())
            with self.lock:
                self.waiting[gid] = _Wait(decision, stamp, request_stamp, evidence_stamp, issue, notice)
            return None
        with self.lock:
            if not self.manager.current(mandate):
                self.suspended.add(gid)
                return None
            if (_stamp(decision.lstat()) != stamp or _request_stamp(request) != request_stamp
                    or evidence_stamp and _request_stamp(evidence_file, EVIDENCE_LIMIT) != evidence_stamp):
                raise Refusal("CHANGED_TRIAL_REVIEW")
            _publish(recorded,verdict)
        return signed, dict(plan, trial=checksum, decision=digest(verdict))

    def checked_trial(self, mandate, number):
        """Pure read. Re-bind the signed decision and evidence to this mandate and round."""
        d = self.wb.gdir(mandate["goal"])
        ref = read_json(d/f"proposal-{number}.json")
        item = self.host.resolve(ref)
        if digest(["proposal",item]) != ref or item["round"] != number or item["mandate"] != digest(mandate):
            raise Refusal("CHANGED_PROPOSAL")
        plan,packet = self._build(mandate,item)
        raw = serialized(packet)
        checkout = sha256(raw).hexdigest()
        verdict = read_json(d/f"decision-{number}.json")
        folder = self.host.root/"trial-requests"
        if (read_json(d/f"trial-{number}.json") != checkout or folder.is_symlink()
                or read_source(folder,dict(path=checkout+".json",sha256=checkout), len(raw)) != raw
                or _read_decision(folder/(checkout+".decision"))[0] != verdict):
            raise Refusal("CHANGED_TRIAL_REVIEW")
        signed = _decision(self.host,checkout,verdict)
        if (packet["protocol"] in (TRIAL_V2,work_order.TRIAL) and
                _evidence(self.host,folder/(checkout+".evidence"),raw,verdict)[1]):
            raise Refusal("CHANGED_TRIAL_REVIEW")
        return signed, dict(plan, trial=checkout, decision=digest(verdict))

    def validate_approval(self,mandate):
        """Recreate the exact, private trial that the independent reviewer exercised."""
        for number in (1,2):
            signed, plan = self.checked_trial(mandate, number)
            if signed["decision"] == "pass":
                return plan
        raise Refusal("NOT_APPROVED")

    def _step(self,gid,*,review_only=False):
        """Return True only to hand a verified revision back to the model worker."""
        d = self.wb.gdir(gid)
        with self.lock:
            if not review_only:
                self.queued.discard(gid)
            self.suspended.discard(gid)
        if (d/"meta.json").exists() or os.path.lexists(d/"development-paused"):
            return
        stop = d/"development-stop.json"
        if os.path.lexists(stop) and (stop.is_symlink() or read_json(stop) != dict(reason="proposal")):
            return
        m = self.manager.mandate(gid)
        feedback = ""
        for number in (1,2):
            if not self.manager.current(m):
                with self.lock:
                    self.suspended.add(gid)
                return
            output = d/f"proposal-{number}.json"
            saved = os.path.lexists(output)
            if not saved:
                if (review_only and number == 1 and m.get("reviewProtocol")!=work_order.TRIAL
                        or os.path.lexists(d/f"trial-{number}.json")
                        or os.path.lexists(d/f"decision-{number}.json")):
                    raise Refusal("MISSING_PROPOSAL_RECORD")
                if review_only:
                    # A signed revision needs another draft. Only the model worker
                    # can revalidate any technical stop, acquire budget or infer.
                    return True
            if stop.exists() and number == (2 if (d/"requested-2.json").exists() else 1):
                from .proposal_trace import revalidate
                try:
                    check = revalidate(self.manager,m,number,feedback)
                except (Refusal, ValueError, KeyError, OSError):
                    return
                with self.lock:
                    if not self.manager.current(m) or read_json(stop) != dict(reason="proposal"):
                        return
                    _publish(d/f"revalidated-{number}.json",dict(original=read_json(stop),proof=check))
                    stop.unlink()
            if saved:
                ref = read_json(output)
                entry = self.host.resolve(ref)
                if digest(["proposal",entry]) != ref or entry["mandate"] != digest(m) or entry["round"] != number:
                    raise Refusal("INVALID_PROPOSAL")
            else:
                entry = self._draft(m,number,feedback)
            if not entry:
                return
            checked = self._evaluate(m,entry)
            if not checked:
                return
            signed, plan = checked
            if signed["decision"] == "pass":
                with ExitStack() as admission:
                    try:
                        admission.enter_context(command(self.wb,gid))
                    except Busy:
                        # A reviewer may still hold this goal immediately after publishing
                        # its decision. No work has started. Re-read the signed originals
                        # on the next scan, without retrying submit() or a model request.
                        with self.lock:
                            self.waiting[gid] = None
                        return
                    with self.lock:
                        if (d/"meta.json").exists():
                            return
                        if not self.manager.current(m):
                            self.suspended.add(gid)
                            return
                        ref = self.host.store("plan",plan)
                        _publish(d/"approved-plan.json",ref)
                        self.manager.restore(gid)
                        draft = proposal(ref,plan)
                        self.wb.submit(m["body"]["text"],draft,_gid=gid)
                return
            feedback = signed["reason"]
        self._fail(gid,"rejected")
