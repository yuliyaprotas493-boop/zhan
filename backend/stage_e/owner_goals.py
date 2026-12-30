"""Explicitly bounded, owner-issued local text orders. Orca owns the actual task and review."""
from base64 import b64decode
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import fcntl
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
from time import monotonic
from uuid import uuid4

from batch2_protocol import Refusal, digest
from . import orca_evidence, owner_methods as methods, owner_learning as learning
from .dialogue_math import discrepancies
from .dialogue_store import check, identifier, now, Conflict
from .legacy_source import _sensitive, read_snapshot
from .local_project import _publish
from .orca_local_goal import _private, _read, _stamp
from .seat_documents import _SECRET

LOG=logging.getLogger(__name__)
_WORKER=Path(__file__).resolve().parents[2]/"scripts/zhan_goal_worker.py"
# Each entry is a bounded role in a temporary work group. It confers no
# enduring appointment, account grant, filesystem access or tool permission.
_KINDS={
    "budget":("hu.1","核算本次预算。","核对原文数字和单位，列出算式、总支出和结余，说明是否超支。"),
    "plan":("zhongshu.1","制定可执行的行动计划。","给出可执行的步骤、先后顺序和验收办法，说明限制。"),
    "document":("li_ritual.1","完成一份中文文稿。","按原要求给出可直接使用的文稿，不编造未知事实。"),
    "risk_report":("xing.1","检查风险并提出应对建议。","列出主要风险、触发条件和应对办法，区分事实与推断。"),
}
_LIMIT=4
_FAILURE="这份任务的本机记录无法核对，未继续办理。"
_STALE="申请或任务版本已变化，请核对最新进度。"
_BUSY="有一项本机任务还在办理，请先查看它的进度。"


def _contract(body, binding, at):
    action=body["kind"]
    seat, objective, rule=_KINDS[action]
    return dict(requestId=body["requestId"],authorizationRef="v9-local-"+binding,
                originalInput=body["text"],objective=objective,
                boundaries="只依据本次原话交付中文文字。不得使用工具、订阅、外部服务或代用户操作。",
                acceptance=rule,expiresAt=at/1000+86400,maxDispatches=2,retryDelaySec=30,
                steps=[dict(key="text",seat=seat,action=action,instruction=rule,effort="min",dependsOn=[])])


def _validate(body):
    check(isinstance(body,dict) and body.get("op") in ("start","read","stop","accept","check","older","member","withdraw","retire","prefer","clear","resetDefault","candidate","propose","learn"))
    op=body["op"]
    if op=="accept" and "after" in body:
        check(set(body)=={"op","requestId","seal","after"} and identifier(body["requestId"])
              and orca_evidence._digest(body["seal"]))
        after=body["after"]
        check(type(after) is dict and set(after)=={"op","seal","maxCalls"} and after["op"]=="learn" and
              orca_evidence._digest(after["seal"]) and type(after["maxCalls"]) is int and after["maxCalls"]==1)
        return
    if op=="learn":
        check(set(body)=={"op","requestId","seal","maxCalls"} and identifier(body["requestId"]) and
              orca_evidence._digest(body["seal"]) and type(body["maxCalls"]) is int and body["maxCalls"]==1)
        return
    if op=="member":
        check(set(body)-{"requestId"}=={"op","member"} and ("requestId" not in body or identifier(body["requestId"])))
        methods.member_filter(body["member"])
        return
    check(identifier(body.get("requestId")))
    if op=="start":
        check(set(body)-{"method","assignedTo"}=={"op","requestId","text","kind","revision","maxCalls"} and
              isinstance(body["kind"],str) and body["kind"] in _KINDS and identifier(body["revision"]) and
              type(body["maxCalls"]) is int and body["maxCalls"]==_LIMIT)
        if "assignedTo" in body:
            check(body["assignedTo"]==methods.responsible(_KINDS[body["kind"]][0]),_STALE)
        if "method" in body:
            source=body["method"]
            check(isinstance(source,dict) and set(source)-{"via"}=={"source","seal"} and
                  source.get("via","manual") in ("default","manual") and identifier(source["source"])
                  and orca_evidence._digest(source["seal"]) and source["source"]!=body["requestId"])
        text=body["text"]
        check(isinstance(text,str) and 1<=len(text)<=1200 and text.strip() and
              all(c.isprintable() or c in "\n\r\t　" for c in text) and not _SECRET.search(text)
              and not _sensitive(text),"请写 1 至 1200 字的普通文字，不含凭据或私有路径。")
    elif op=="resetDefault":
        check(set(body)=={"op","requestId","kind","seal"} and type(body["kind"]) is str
              and body["kind"] in _KINDS and orca_evidence._digest(body["seal"]))
    elif op in ("accept","stop","check","withdraw","retire","prefer","clear","candidate","propose"):
        check(set(body)=={"op","requestId","seal"} and orca_evidence._digest(body["seal"]))
    else:
        check(set(body)=={"op","requestId"})


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_goal_runs'").fetchone()


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS owner_goal_runs (
        id TEXT PRIMARY KEY, request TEXT NOT NULL, at INTEGER NOT NULL,
        contract TEXT NOT NULL, models TEXT NOT NULL, state TEXT NOT NULL,
        receipt TEXT, accepted INTEGER)""")


def _get(db, key):
    check(_exists(db),_STALE)
    row=db.execute("SELECT request,at,contract,models,state,receipt,accepted FROM owner_goal_runs WHERE id=?",(key,)).fetchone()
    check(row,_STALE)
    request,at,contract,models,state,receipt,accepted=row
    return methods.attach(db,dict(id=key,request=request,at=at,contract=json.loads(contract),models=json.loads(models),
                state=state,receipt=json.loads(receipt) if receipt else None,accepted=accepted))


def _meter(folder,*,pin=None):
    """Project only successful counters and current work, never raw model input."""
    path=folder/"ledger"/"local-usage.jsonl"
    if os.path.lexists(path.parent):
        _private(path.parent)
    if not os.path.lexists(path):
        check(pin is None,_FAILURE)
        return dict(calls=0,completed=0,measured=0,prompt=0,completion=0,phase="checking")
    info=_stamp(path)
    check(info[2]<=65536,_FAILURE)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        data=f.read(65537)
    check(len(data)<=65536 and (pin is None or (info==_stamp(path) and data.endswith(b"\n") and
          sha256(data).hexdigest()==pin)),_FAILURE)
    started,completed,ended={},set(),set()
    counts=Counter()
    by_role={role:dict(calls=0,measured=0,prompt=0,completion=0) for role in ("author","review")}
    measured=0
    timed_out=False
    phase="checking"
    for raw in data.splitlines(keepends=True):
        if not raw.endswith(b"\n"):
            break
        entry=json.loads(raw)
        key,role=entry["invocation"],entry["role"]
        check(role in ("author","review"),_FAILURE)
        if entry["state"]=="reserved":
            check(key not in started and len(started)<_LIMIT,_FAILURE)
            started[key]=(role,entry["engine"],entry["request"])
            by_role[role]["calls"]+=1
            phase=("repair" if len(started)>2 else "author") if role=="author" else "review"
        else:
            check(started.get(key)==(role,entry["engine"],entry["request"]) and key not in ended,_FAILURE)
            ended.add(key)
            if entry["state"]=="stopped":
                timed_out|=entry.get("reason")=="TIMEOUT"
                if "counts" not in entry:
                    continue
            else:
                check(entry["state"]=="generated",_FAILURE)
                completed.add(key)
            measured+=1
            by_role[role]["measured"]+=1
            for name in ("prompt","completion"):
                n=entry["counts"][name]
                check(type(n) is int and n>0,_FAILURE)
                counts[name]+=n
                by_role[role][name]+=n
    return dict(calls=len(started),completed=len(completed),measured=measured,prompt=counts["prompt"],
                completion=counts["completion"],phase=phase,roles=by_role,**({"timeout":True} if timed_out else {}))


def _proof(folder, record, receipt):
    """Read the original bounded export; never infer user acceptance from an approval."""
    check(_read(folder/"contract.json")==record["contract"] and _read(folder/"finish.json")==receipt and
          receipt["models"]==record["models"] and receipt["ownerAccepted"] is False and
          receipt["reviewArithmetic"] is True and receipt["familyVerified"] is False and
          type(receipt["calls"]) is int and 0<=receipt["calls"]<=_LIMIT and
          receipt["dispatches"]<=2 and 0<=receipt["repairs"]<=1,_FAILURE)
    check(orca_evidence._digest(receipt["usageSha256"]) and isinstance(receipt["goal"],str) and receipt["goal"],_FAILURE)
    meter=_meter(folder,pin=receipt["usageSha256"])
    check(meter["calls"]==meter["completed"]==receipt["calls"],_FAILURE)
    pin=receipt["evidenceSha256"]
    check(orca_evidence._digest(pin),_FAILURE)
    raw=read_snapshot(folder/"export",orca_evidence.NAME,limit=65536,sha256=pin)
    # An expired export remains a historical record, never a renewed grant.
    check(isinstance(raw,dict) and raw["at"]<=now() and raw["expires"]<=int(record["contract"]["expiresAt"]*1000)+1,_FAILURE)
    view=orca_evidence.project(raw,raw["at"])
    step,=view["steps"]
    plan=record["contract"]["steps"][0]
    check(step["seat"]==plan["seat"] and step["action"]==plan["action"] and
          view["dispatchCount"]==receipt["dispatches"] and step["repairs"]==receipt["repairs"],_FAILURE)
    detail=dict(snapshot=pin,step=step,expired=now()>=min(raw["expires"],int(record["contract"]["expiresAt"]*1000)),meter=meter)
    if receipt["outcome"]=="approved":
        check(receipt["decision"]=="approve" and receipt["state"]=="accepted" and
              not receipt["discrepancies"] and view["phase"]=="waiting_user_acceptance" and
              step["review"]["method"]=="model" and receipt["calls"]==2*receipt["dispatches"],_FAILURE)
        file,=raw["files"]
        check(file["kind"]=="txt" and receipt["attachmentSha256"]==file["sha256"]==step["outputDigest"],_FAILURE)
        text=b64decode(file["base64"],validate=True).decode()
        archive=folder/"ledger"/"goal-artifacts"
        _private(archive)
        original=archive/"result.txt"
        info=_stamp(original)
        check(info[2]==len(text.encode())<=65536 and not discrepancies(text),_FAILURE)
        with os.fdopen(os.open(original,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
            check(f.read(65537)==text.encode() and info==_stamp(original),_FAILURE)
        detail["text"]=text
    return detail


@contextmanager
def _gate(accepting):
    if not accepting:
        yield None,()
        return
    parent,child=socket.socketpair()
    with parent,child:
        parent.setblocking(False)
        yield parent,(child.fileno(),)


def _expected(record,proof):
    step=proof["step"]
    return dict(goal=record["receipt"]["goal"],revision=step["revision"],
                output=step["outputDigest"],review=step["review"]["evidenceDigest"])


def _run(folder, request, current):
    """The worker gets no inherited provider settings, workspaces or credentials."""
    check(current(),_STALE)
    cmd=[sys.executable,"-IB",str(_WORKER),str(folder)]
    # For an owner signature the child pauses immediately before the native write.
    # The parent must still hold exactly this book and this one admission.
    accepting=request["op"]=="accept"
    with _gate(accepting) as (gate,fds), subprocess.Popen(
            cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            pass_fds=fds,cwd=folder,env={"PATH":os.defpath,"LANG":"C.UTF-8","TMPDIR":str(folder)}) as process:
        payload=json.dumps(dict(request,gate=fds[0]) if fds else request).encode()
        deadline=monotonic()+(1100 if request["op"]=="start" else 12)
        revoked=False
        while True:
            try:
                raw=process.communicate(payload,timeout=0.08 if gate else 0.75)[0]
                break
            except subprocess.TimeoutExpired:
                payload=None
                if not revoked and (not current() or monotonic()>deadline):
                    if request["op"]=="start":
                        _publish(folder/"STOP",dict(stop=True))
                    deadline=monotonic()+(25 if request["op"]=="start" else 1)
                    revoked=True
                if gate:
                    try:
                        check(gate.recv(1)==b"?",_FAILURE)
                        gate.sendall(b"+" if not revoked and current() else b"-")
                        gate=None
                    except BlockingIOError:
                        pass
                if revoked and monotonic()>deadline:
                    process.kill()
                    process.wait()
                    raise Conflict(_FAILURE)
        # A fast exit can cross the last poll and revocation in either order.
        # Leave the same durable denial as in the timeout path before recovery
        # is allowed to look at an otherwise complete native receipt.
        if revoked or not current() or monotonic()>deadline:
            if request["op"]=="start":
                _publish(folder/"STOP",dict(stop=True))
            raise Conflict(_FAILURE)
        check(len(raw)<=65536,_FAILURE)
        result=json.loads(raw)
        if process.returncode!=0:
            LOG.warning("Local work stopped: %s %s",result.get("error"),result.get("locations"))
            raise Conflict(_FAILURE)
        return result


class Orders:
    """One admitted order at a time. A browser refresh only reads the same receipt."""
    def __init__(self,service):
        self.service=service
        self.base=service.host.root/"owner-orders"
        self.session=str(uuid4())
        self.guard=threading.Lock()
        self.grant=threading.Lock()
        self.cancel=threading.Event()
        self.thread=None
        self.active=None

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def revoke(self):
        # check() may run on another thread while handle() is waiting for the worker.
        with self.grant:
            self.session=str(uuid4())
            self.cancel.set()

    def close(self):
        self.revoke()
        if self.thread:
            self.thread.join()

    @contextmanager
    def exclusive(self):
        self.base.mkdir(mode=0o700,exist_ok=True)
        _private(self.base)
        fd=os.open(self.base,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
        try:
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise Conflict(_BUSY) from None
            yield
        finally:
            os.close(fd)

    def authorized(self,book,seat,team,source):
        try:
            if (self.service.check() is not book or self.cancel.is_set() or
                    methods.participants(self.service,seat)!=team):
                return False
            if source:
                with book._db() as db:
                    origin=_get(db,source)
                    if origin.get("withdrawn") or origin["state"]!="accepted":
                        return False
            return not self.cancel.is_set()
        except Exception:
            return False

    def folder(self,key):
        check(identifier(key))
        folder=self.base/key
        _private(self.base)
        _private(folder)
        return folder

    def _seal(self,record,op):
        return digest(["owner-goal-v1",self.session,op,record["id"],record["request"],
                       record["state"],record["receipt"],record["accepted"]])

    def _summary(self,record,*,detail=False):
        contract=record["contract"]
        info=dict(id=record["id"],at=record["at"],kind=contract["steps"][0]["action"],
                  text=contract["originalInput"],state=record["state"],models=record["models"],
                  accepted=record["accepted"],maxCalls=_LIMIT)
        if record.get("team"):
            info["team"]={role:dict(id=r["id"],name=r["name"]) for role,r in record["team"].items()}
            if record["source"]:
                info["origin"]=record["source"]
        if record["receipt"]:
            info.update(repairs=record["receipt"]["repairs"],decision=record["receipt"]["decision"])
        if detail or info["state"]=="running":
            folder=self.folder(record["id"])
            if detail and record["receipt"]:
                proof=_proof(folder,record,record["receipt"])
                info["meter"]=proof.pop("meter")
                info["proof"]=proof
                if record.get("source") and proof.get("text") and info["state"] in ("ready","accepted"):
                    info["formatMatched"]=methods.check_format(contract["steps"][0],proof["text"])
                if info["state"]=="checking":
                    info["seal"]=self._seal(record,"check")
                elif info["state"]=="ready" and not proof["expired"] and not os.path.lexists(folder/"STOP"):
                    info["seal"]=self._seal(record,"accept")
            else:
                info["meter"]=_meter(folder)
                if info["state"]=="running" and self.active==record["id"] and not self.cancel.is_set():
                    info["seal"]=self._seal(record,"stop")
        return info

    def _settle(self,key,book):
        with book._db() as db:
            record=_get(db,key)
        folder=self.folder(key)
        team=record.get("team")
        seat=record["contract"]["steps"][0]["seat"]
        if team and not self.authorized(book,seat,team,record.get("source")):
            _publish(folder/"STOP",dict(stop=True))
        result=None
        state="interrupted"
        try:
            if (folder/"finish.json").exists():
                receipt=_read(folder/"finish.json")
                detail=_proof(folder,record,receipt)
                result=receipt
                state="ready" if detail.get("text") and not os.path.lexists(folder/"STOP") else "blocked"
            elif os.path.lexists(folder/"STOP"):
                state="stopped"
        except Exception as exc:
            LOG.warning("Local order could not be reconciled: %s",type(exc).__name__)
        with book._db(write=True) as db:
            db.execute("UPDATE owner_goal_runs SET state=?,receipt=? WHERE id=? AND state='running'",
                       (state,json.dumps(result) if result else None,key))

    def _work(self,key,book,request,lease,team,source):
        try:
            try:
                seat=request["contract"]["steps"][0]["seat"]
                _run(self.folder(key),request,lambda:self.authorized(book,seat,team,source))
            except Exception as exc:
                LOG.warning("Local work paused: %s",type(exc).__name__)
            with self.guard:
                # A withdrawn discussion grant can also deny the next database
                # read. Preserve cancellation before opening the book again.
                if not self.authorized(book,seat,team,source):
                    _publish(self.folder(key)/"STOP",dict(stop=True))
                self._settle(key,book)
        except Exception:
            LOG.warning("Local work pending authorized reconciliation")
        finally:
            lease.__exit__(None,None,None)
            self.active=None
            self.service.changed()

    def _recover(self,book):
        if self.busy():
            return
        with book._db() as db:
            if not _exists(db):
                return
            keys=[row[0] for row in db.execute("SELECT id FROM owner_goal_runs WHERE state='running'")]
            unfinished=learning.pending(db)
        if keys or unfinished:
            try:
                with self.exclusive():
                    if unfinished:
                        with book._db(write=True) as db:
                            learning.recover(db)
                    for key in keys:
                        self._settle(key,book)
            except Conflict as err:
                if str(err)!=_BUSY:
                    raise

    def _verify_owner(self,book,record,revision,proof):
        """Verify the native decision independently of learning and formatting."""
        check(record["state"] in ("ready","accepted"),_STALE)
        folder=self.folder(record["id"])
        expected=_expected(record,proof)
        outcome=_run(folder,dict(op="check",expected=expected,contract=record["contract"]),
                     lambda:self.service.check() is book and self.session==revision)
        accepted=record["state"]=="accepted"
        check(outcome==dict(expected,accepted=accepted) and outcome["accepted"] is accepted,_FAILURE)
        check(self.service.check() is book and self.session==revision,_STALE)
        with book._db() as db:
            check(_get(db,record["id"])==record,_STALE)
        if accepted:
            proof["ownerVerified"]=True

    def _verified_method(self,book,record,revision,proof=None,*,strict=True):
        check(record["state"]=="accepted",_STALE)
        if proof is None:
            proof=_proof(self.folder(record["id"]),record,record["receipt"])
        self._verify_owner(book,record,revision,proof)
        with book._db() as db:
            check(_get(db,record["id"])==record,_STALE)
            guide=methods.method(record,proof,db,revision)
            if guide and guide.get("preferred"):
                try:
                    learning.verify_default(db,book,record,proof,guide)
                except (Conflict,ValueError,TypeError,KeyError,RecursionError):
                    if strict:
                        raise Conflict(_STALE) from None
                    guide["proposalUnverified"]=True
            return guide

    def _proposal(self,book,record,proof,method,revision,request):
        """Normalize with the official proposer. One private record shares the withdrawal transaction."""
        from tempfile import TemporaryDirectory
        ident=record["id"]
        token=digest(["private-propose-v1",self._seal(record,"propose"),method["seal"]])
        method["proposalSeal"]=token
        create=request["op"] in ("propose","learn") or request["op"]=="accept" and "after" in request
        if request["op"]=="propose":
            check(request["seal"]==token,_STALE)
        def current(db):
            check(self.service.check() is book and revision==self.session and _get(db,ident)==record,_STALE)
            guide=methods.method(record,proof,db,revision)
            check(guide and guide.get("seal")==method["seal"],_STALE)
        with book._db() as db:
            current(db)
            existing=methods.registration(db,ident)
        if not existing and not create:
            return
        docs=methods.draft(record,proof,method,method["seal"])
        if not existing:
            # Keep the operator's independent review store outside the app. The
            # signed delivery stays authoritative even if the client loses a reply.
            with TemporaryDirectory(dir=self.base.parent) as temp:
                root=Path(temp)
                for name,doc in docs.items():
                    _publish(root/name,doc)
                tool=_WORKER.with_name("learning_loop.py")
                result=subprocess.run([sys.executable,"-IB",str(tool),"--store",str(root/"pending"),
                    "--repo-root",temp,"propose","--json-file","candidate.json"],cwd=root,
                    timeout=8,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    env={"HOME":temp,"LANG":"C.UTF-8"})
                check(result.returncode==0 and json.loads(result.stdout)["status"]=="pending_review",_FAILURE)
                proposal=_read(root/"pending"/"candidates.jsonl")
            fresh=self._verified_method(book,record,revision)
            check(fresh and fresh.get("seal")==method["seal"],_STALE)
            with book._db(write=True) as db:
                current(db)
                existing=methods.registration(db,ident,proposal,docs)
                methods.registered_id(existing,docs,record["accepted"])
        method["proposalId"]=methods.registered_id(existing,docs,record["accepted"])

    def _prefer(self,book,body):
        key=body["requestId"]
        revision=self.session
        with book._db() as db:
            record=_get(db,key)
        guide=self._verified_method(book,record,revision,strict=body["op"]!="clear")
        check(guide and not guide["withdrawn"] and guide["choiceSeal"]==body["seal"],_STALE)
        if body["op"]=="prefer":
            seat=_KINDS[guide["kind"]][0]
            check(methods.participants(self.service,seat)["author"]["id"]==guide["author"],_STALE)
        with book._db(write=True) as db:
            check(_get(db,key)==record and self.service.check() is book and self.session==revision,_STALE)
            methods.choose(db,guide,body["op"],body["seal"],now())
        return key

    def _withdraw(self,book,body):
        key=body["requestId"]
        with book._db(write=True) as db:
            record=_get(db,key)
            check(record.get("team") and record["state"]=="accepted" and record["withdrawn"] is None,_STALE)
            op=body["op"]
            check(self._seal(record,op)==body["seal"] and
                  (op=="withdraw" or op=="retire" and methods.recoverable(db,record)),_STALE)
            check(self.service.check() is book,_STALE)
            methods.withdraw(db,key,now())
        return key

    def _start(self,book,body):
        key=body["requestId"]
        binding=digest(["v9-owner-order",book.binding,body])
        with book._db() as db:
            if _exists(db):
                saved=db.execute("SELECT request FROM owner_goal_runs WHERE id=?",(key,)).fetchone()
                if saved:
                    check(saved[0]==binding,_STALE)
                    return key
        check(self.available and self.session==body["revision"],_STALE)
        check(not self.busy(),_BUSY)
        seat=_KINDS[body["kind"]][0]
        team=methods.participants(self.service,seat)
        check("assignedTo" not in body or team["author"]["id"]==body["assignedTo"],_STALE)
        source=None
        if chosen:=body.get("method"):
            source=chosen["source"]
            with book._db() as db:
                prior=_get(db,source)
                prior_choice=methods.selection(db,body["kind"])
            if chosen.get("via")=="default":
                check(prior_choice[1]==source,_STALE)
            prior_proof=_proof(self.folder(source),prior,prior["receipt"])
            guide=self._verified_method(book,prior,body["revision"],prior_proof)
            check(guide and guide.get("seal")==chosen["seal"] and guide["author"]==team["author"]["id"]
                  and guide["kind"]==body["kind"] and not guide["withdrawn"],_STALE)
        at=now()
        contract=_contract(body,binding,at)
        contract["authorizationRef"]=methods.binding(binding,team,source)
        if source:
            contract["steps"][0]["instruction"]+=" 本人仅本次选用的写法，服从当前要求："+guide["text"]
        models=self._models()
        request=dict(op="start",author=str(self.service.alternate_root),review=str(self.service.root),
                     models=models,contract=contract,threads=4)
        lease=self.exclusive()
        lease.__enter__()
        try:
            with book._db(write=True) as db:
                _setup(db)
                check(not db.execute("SELECT 1 FROM owner_goal_runs WHERE state='running' LIMIT 1").fetchone(),_BUSY)
                if source:
                    check(_get(db,source)==prior and methods.selection(db,body["kind"])==prior_choice,_STALE)
                check(methods.participants(self.service,seat)==team,_STALE)
                methods.save(db,key,team,source)
                if source:
                    learning.bind_use(db,book,key,binding,prior,guide,prior_proof,chosen.get("via","manual"),at)
                folder=self.base/key
                check(not os.path.lexists(folder),_STALE)
                folder.mkdir(mode=0o700)
                _private(folder)
                _publish(folder/"contract.json",contract)
                db.execute("INSERT INTO owner_goal_runs(id,request,at,contract,models,state) VALUES (?,?,?,?,?,'running')",
                           (key,binding,at,json.dumps(contract,ensure_ascii=False),json.dumps(models)))
                check(self.service.check() is book,_STALE)
                with self.grant:
                    check(self.session==body["revision"],_STALE)
                    self.session=str(uuid4())
                    self.cancel.clear()
            self.active=key
            self.thread=threading.Thread(target=self._work, args=(key,book,request,lease,team,source),daemon=True,
                                         name="v9-private-goal")
            self.thread.start()
        except Exception:
            lease.__exit__(None,None,None)
            raise
        return key

    def _models(self):
        return dict(author=self.service.alternate,review=self.service.available)

    @property
    def available(self):
        return bool(self.service.alternate and self.service.available and _WORKER.is_file())

    def _decide(self,book,body):
        key=body["requestId"]
        with book._db() as db:
            record=_get(db,key)
        if body["op"]=="accept" and record["state"]=="accepted":
            # Never call the native acceptance a second time or append a late grant.
            check("after" not in body,_STALE)
            return key
        revision=self.session
        check(body["seal"]==self._seal(record,body["op"]),_STALE)
        if body["op"]=="stop":
            check(record["state"]=="running" and self.active==key and self.busy(),_STALE)
            self.cancel.set()
            _publish(self.folder(key)/"STOP",dict(stop=True))
            return key
        check(record["state"] in ("ready","checking"),_STALE)
        folder=self.folder(key)
        proof=_proof(folder,record,record["receipt"])
        check(proof.get("text") and (body["op"]=="check" or (not proof["expired"] and not os.path.lexists(folder/"STOP"))),"原任务已过期，请保留原件，重新授权后再办理。")
        expected=_expected(record,proof)
        op=body["op"]
        check(op=="check" if record["state"]=="checking" else op=="accept",_STALE)
        if "after" in body:
            # Refuse before accepting if any part of the optional authorization changed.
            option,_=learning.offer(self,book,record,proof)
            check(body["after"]["seal"]==option["seal"],_STALE)
        with self.exclusive():
            with book._db(write=True) as db:
                check(_get(db,key)==record,_STALE)
                db.execute("UPDATE owner_goal_runs SET state='checking' WHERE id=?",(key,))
            # A crash here leaves a read-only reconciliation, not an automatic repeat.
            def current():
                try:
                    return self.service.check() is book and self.session==revision
                except Exception:
                    return False
            outcome=_run(folder,dict(op=op,expected=expected,contract=record["contract"]),current)
            check(type(outcome.get("accepted")) is bool and outcome==dict(expected,accepted=outcome["accepted"]),_FAILURE)
            accepted=outcome["accepted"]
            with book._db(write=True) as db:
                check(_get(db,key)["state"]=="checking",_STALE)
                db.execute("UPDATE owner_goal_runs SET state=?,accepted=? WHERE id=?",
                           ("accepted" if accepted else "ready",now() if accepted else None,key))
        return key

    def handle(self,body):
        key=None
        cursor=None
        member=None
        if body is not None:
            _validate(body)
        with self.guard:
            book=self.service.check()
            self._recover(book)
            if body:
                op=body["op"]
                if op=="start":
                    key=self._start(book,body)
                elif op=="member":
                    member=body["member"]
                    cursor=body.get("requestId")
                elif op=="resetDefault":
                    revision=self.session
                    with book._db(write=True) as db:
                        check(self.service.check() is book and revision==self.session,_STALE)
                        methods.reset(db,revision,body["kind"],body["requestId"],body["seal"],now())
                elif op in ("prefer","clear"):
                    key=self._prefer(book,body)
                elif op in ("withdraw","retire"):
                    removed=self._withdraw(book,body)
                    if op=="withdraw":
                        key=removed
                elif op=="older":
                    cursor=body["requestId"]
                elif op in ("read","candidate","propose","learn"):
                    key=body["requestId"]
                else:
                    key=self._decide(book,body)
            with book._db() as db:
                rows=[]
                if _exists(db) and (not member or methods.exists(db)):
                    clause=""
                    args=()
                    if member:
                        condition,args=methods.member_filter(member)
                        clause=" WHERE "+condition
                    if cursor:
                        row=db.execute("SELECT rowid FROM owner_goal_runs WHERE id=?",(cursor,)).fetchone()
                        check(row,_STALE)
                        clause+=(" AND " if clause else " WHERE ")+"rowid<?"
                        args+=(row[0],)
                    for (ident,) in db.execute("SELECT id FROM owner_goal_runs"+clause+" ORDER BY rowid DESC LIMIT 21",args):
                        record=_get(db,ident)
                        row=self._summary(record)
                        if not member and methods.recoverable(db,record):
                            row["retireSeal"]=self._seal(record,"retire")
                        rows.append(row)
                result=dict(version=1,liveDispatch=False,actionAllowed=False,enabled=self.available,
                            revision=self.session,models=self._models(),rows=rows[:20],more=len(rows)>20)
                if member:
                    try:
                        profile=learning.profile(db,member)
                        if profile and profile.pop("unverified",0):
                            result["memoryUnavailable"]=True
                        if profile and profile["entries"]:
                            result["memory"]=profile
                    except (Conflict,KeyError,ValueError,TypeError):
                        result["memoryUnavailable"]=True
                if body and body["op"]=="retire":
                    result["retired"]=removed
                if not member and methods.exists(db):
                    current={kind:v for kind in _KINDS if (v:=methods.selection(db,kind))[1] is not None}
                    result["preferences"]={kind:v[1] for kind,v in current.items()}
                    result["resetSeals"]={kind:methods.reset_seal(self.session,kind,v) for kind,v in current.items()}
                if key:
                    record=_get(db,key)
                    result["item"]=self._summary(record,detail=True)
            if member and self.available:
                for kind,(seat,*_) in _KINDS.items():
                    if methods.responsible(seat)==member:
                        try:
                            author=methods.participants(self.service,seat)["author"]
                            result["assignment"]=dict(kind=kind,member=author["id"],name=author["name"])
                        except Conflict:
                            # Paused members remain visible as past contributors.
                            pass
                        break
            if key and record["state"]=="ready" and result["item"].get("seal"):
                try:
                    result["item"]["learnOffer"],_=learning.offer(self,book,record,result["item"]["proof"])
                except (Conflict,KeyError,ValueError,TypeError):
                    # The owner can always inspect and sign without requesting a review.
                    pass
            # A previous browser response (or a copied export) cannot prove acceptance.
            if key and record["state"]=="accepted":
                proof=result["item"]["proof"]
                method=self._verified_method(book,record,result["revision"],proof,strict=False)
                if method:
                    if not method["withdrawn"]:
                        method["withdrawSeal"]=self._seal(record,"withdraw")
                        try:
                            check(not method.get("proposalUnverified"),_STALE)
                            admission=learning.permission(self,book,record,method,body,proof)
                            self._proposal(book,record,proof,method,result["revision"],body)
                            learning.describe(self,book,record,proof,method,result["revision"],admission)
                        except Exception:
                            if body["op"] in ("propose","learn"):
                                raise Conflict(_STALE) from None
                            for field in ("proposalSeal","proposalId","learnSeal","learnRole","learnModel"):
                                method.pop(field,None)
                            method["proposalUnverified"]=True
                    result["item"]["method"]=method
            if body and body["op"]=="learn":
                check(record["state"]=="accepted" and method and method.get("learning"),_STALE)
            if body and body["op"]=="propose":
                check(record["state"]=="accepted" and method and method.get("proposalId"),_STALE)
            if body and body["op"]=="candidate":
                check(record["state"]=="accepted" and method and not method.get("proposalUnverified"),_STALE)
                result["candidate"]=methods.candidate(record,proof,method,body["seal"])
            check(self.service.check() is book and self.session==result["revision"],_STALE)
            return result


def handle(service,body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    with service.lock:
        if not hasattr(service,"local_orders"):
            service.local_orders=Orders(service)
        orders=service.local_orders
    try:
        return orders.handle(body)
    except (Conflict,Refusal):
        raise
    except Exception as exc:
        LOG.warning("Local order could not be read: %s",type(exc).__name__)
        raise Conflict(_FAILURE) from None
