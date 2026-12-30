"""Explicit owner permission and a separately signed, scope-limited control comparison.

The owner log is in the project request database. It does not confirm a member
experience. Confirmed members' records alone do not give this project permission.
"""
from contextlib import closing
from hashlib import sha256
import logging
import os
import re
import sqlite3
import stat
from time import monotonic
from uuid import uuid4

from batch2_protocol import Refusal, digest
from . import development_recall, experience_verdict
from .development_intake import _db
from .development_queue import serialized
from .local_project import _publish, read_only_records
from .local_review import _verified
from .project_sources import read_source
from .request_identity import Busy, command

_ERRORS = (Refusal, KeyError, ValueError, OSError, AttributeError, TypeError, IndexError,
           sqlite3.Error, ImportError, RuntimeError)
_NOTICE = ("I independently confirm the recorded comparison of these controls on this snapshot. "
           "I sign for the bound review term. This does not approve a new job or user acceptance.")


def _require(ok):
    if not ok:
        raise Refusal("CONTROL_REUSE_DENIED")


def _request(manager, goal, candidates=None):
    if getattr(manager,"commissioned",False):
        from .engineering_memory import review_request
        return review_request(manager,goal,candidates)
    eid, details = development_recall.reviewable(manager,goal,candidates)
    mandate = manager.mandate(goal)
    return dict(protocol="zhan.control-reuse.v1", action="confirm", goal=goal, project=manager.ref,
                scope=manager.host.scope, rehearsal=manager.host.rehearsal, experience=eid,
                target=manager.registry.experience_review_target(eid), reviewer=manager.host.trusted_reviewer,
                seat=mandate["team"]["review"], author=mandate["team"]["decision"]["holder"],
                mandate=digest(mandate), signing_means=_NOTICE, **details)


def _head(manager, goal):
    with closing(_db(manager,read_only=True)) as db:
        return db.execute("""SELECT revision,request,grant_id,enabled FROM development_reuse
                          WHERE goal=? ORDER BY rowid DESC LIMIT 1""",(goal,)).fetchone()


def active(manager):
    with closing(_db(manager,read_only=True)) as db:
        return db.execute("""SELECT goal,revision,request FROM development_reuse WHERE enabled=1
                         AND rowid IN (SELECT MAX(rowid) FROM development_reuse GROUP BY goal)
                         ORDER BY rowid DESC""").fetchall()


def _bound(manager, goal, candidates=None):
    request = _request(manager,goal,candidates)
    head = _head(manager,goal)
    if not head:
        return request, digest(["unasked",request]), None, False
    revision, identifier, grant, enabled = head
    request.update(grant=grant)
    _require(sha256(serialized(request)).hexdigest()==identifier)
    return request, revision, identifier, enabled==1


def _folder(manager):
    return manager.host.root/"reuse-requests"


def _authorized(manager, request, revision, identifier):
    goal = request["goal"]
    return (manager.check() is True and _head(manager, goal)==(revision,identifier,request["grant"],1)
            and manager.current(manager.mandate(goal)))


def _signature(path):
    fd = os.open(path,os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size==64)
        data = f.read(65)
    _require(len(data)==64)
    return data


def _decision(manager, request, revision, identifier, *, apply=False):
    folder = _folder(manager)
    raw = serialized(request)
    _require(read_source(folder,dict(path=identifier+".json",sha256=identifier),len(raw))==raw)
    approve, reject = [folder/(identifier+ext) for ext in (".sig",".reject")]
    def allowed():
        return _authorized(manager,request,revision,identifier) and not os.path.lexists(reject)
    if os.path.lexists(reject):
        _require(not os.path.lexists(approve) and _authorized(manager,request,revision,identifier))
        _require(_verified(manager.host,serialized(dict(request,action="reject")),_signature(reject)))
        return "rejected"
    if not os.path.lexists(approve):
        return "waiting"
    method = experience_verdict.apply if apply else experience_verdict.verify
    method(manager,request,_signature(approve),authorize=allowed)
    _require(allowed())
    return "enabled"


def _confirmation(manager, request, identifier):
    """Look up the local confirmation time, not a purported signer timestamp."""
    kind = "engineering" if manager.commissioned else "control"
    source = "independent-review://" + kind + "-reuse/" + identifier
    with closing(manager.registry._connect()) as db:
        db.execute("PRAGMA query_only=ON")
        row, = db.execute("""SELECT f.fact_id,r.at FROM experience_reviews r
            JOIN experiences e USING(experience_id)
            JOIN responsibility_facts f ON f.fact_id=r.evidence_fact_id
            JOIN assignments a ON a.assignment_id=f.assignment_id
            WHERE e.experience_id=? AND e.status='confirmed' AND r.decision='confirm'
              AND f.source_ref=? AND f.source_system='independent-review' AND f.goal_ref=?
              AND f.member_id=? AND f.outcome='accepted' AND a.status='ended'""",
            (request["experience"],source,request["goal"],request["seat"]["holder"]))
    _require(0 < row["at"] < 253402300800)
    return row["fact_id"], int(row["at"]*1000)


def _stopped_confirmation(manager, request, revision, identifier):
    """Read an already closed record in this accepted project. Never authorize use or backfill."""
    fact, recorded = _confirmation(manager,request,identifier)
    folder, goal = _folder(manager), request["goal"]
    stamp = _stamp(folder,identifier)
    _require(stamp[0] and stamp[1] and stamp[2] is None)
    raw = serialized(request)
    _require(read_source(folder,dict(path=identifier+".json",sha256=identifier),len(raw))==raw)

    def still_stopped():
        return (manager.check() is True and _head(manager,goal)==(revision,identifier,request["grant"],0)
                and _stamp(folder,identifier)==stamp)

    # This callback is restricted to verify(). The live _authorized gate still requires enabled=1.
    checked = experience_verdict.verify(manager,request,_signature(folder/(identifier+".sig")),
                                        authorize=still_stopped)
    _require(checked==fact and still_stopped())
    return recorded


def _tag(value):
    _require(re.fullmatch("[a-f0-9]{64}",value))
    return value[:12]


def _evidence(manager, request, revision, identifier, status, verdict):
    """Only the owner's accepted goal. No raw text, file names, keys or internal member IDs."""
    from . import text_scope, work_order
    mandate = manager.mandate(request["goal"])
    seat = request["seat"]
    custodian = mandate["team"]["engineering" if manager.commissioned else "decision"]
    signer = request["reviewer"]
    _require(request["mandate"]==digest(mandate) and seat==mandate["team"]["review"]
             and seat["seat"]=="core.review" and seat["term"] and seat["available"] is True
             and request["author"]==custodian["holder"]!=seat["holder"]
             and signer==manager.host.trusted_reviewer and digest(signer)==manager.config["reviewer"])
    evidence = dict(version=1, goalId=request["goal"], capsuleSha256=request["capsule"], revision=revision,
                    verdict=verdict, custodian=custodian["name"], reviewer=seat["name"],
                    termStartMs=seat["startedMs"], signer="project",
                    keyTag=sha256(bytes.fromhex(signer["public_key"])).hexdigest()[:12],
                    candidateTag=_tag(request["target"]["candidate_sha256"]), receiptTag=_tag(request["receipt"]))
    if manager.commissioned:
        if manager.local_text and text_scope.program(signer,"reviewer"):
            evidence["signer"]="text"
        evidence.update(files=len(request["files"]), priorGroups=len(work_order.file_comparisons(mandate)))
    if identifier:
        evidence["requestTag"]=_tag(identifier)
    if status=="enabled":  # _decision has just verified the complete signed transaction.
        _, evidence["confirmedMs"] = _confirmation(manager,request,identifier)
    elif status=="disabled":
        try:
            evidence["confirmedMs"] = _stopped_confirmation(manager,request,revision,identifier)
            evidence["verdict"] = "confirmed"
        except _ERRORS:
            evidence["verdict"] = "unverified"
    _require(manager.current(mandate))
    return evidence


@read_only_records()
def describe(manager, goal, candidates, state):
    try:
        try:
            request, revision, identifier, enabled = _bound(manager,goal,candidates)
        except _ERRORS:
            from . import reuse_history
            reuse_history.describe(manager,goal,candidates,state)
            return
        status = "disabled" if identifier else "available"
        verdict = "unasked"
        if enabled:
            try:
                status = _decision(manager,request,revision,identifier)
                verdict = "confirmed" if status=="enabled" else status
            except _ERRORS:
                status = "waiting"  # Remain stoppable even with an invalid or incomplete signature.
                verdict = "unverified"
        try:
            evidence = _evidence(manager,request,revision,identifier,status,verdict)
        except _ERRORS:
            evidence = None  # An old record without details must still be stoppable.
        expected = (revision,identifier,request["grant"],int(enabled)) if identifier else None
        _require(_head(manager,goal)==expected and manager.check() is True)
        state["learning"] = dict(status=status,revision=revision)
        if evidence is not None:
            state["learningEvidence"] = evidence
    except _ERRORS:
        # Ineligible comparison or authority. Delivery is independent of future reuse.
        return


def change(manager, goal, body):
    if set(body)!={"action","revision","capsuleSha256"} or body["action"] not in ("allow","stop"):
        raise ValueError("invalid learning choice")
    host = manager.host
    with command(manager.wb,goal):
        request, previous, identifier, enabled = _bound(manager,goal)
        allow = body["action"]=="allow"
        if (request["capsule"]!=body["capsuleSha256"] or previous!=body["revision"] or allow==enabled):
            raise ValueError("stale permission")
        if not identifier:
            request["grant"] = digest([previous,uuid4().hex])
            identifier = sha256(serialized(request)).hexdigest()
        elif allow:
            _require(not os.path.lexists(_folder(manager)/(identifier+".reject")))
        revision = digest([previous,identifier,body["action"]])
        with closing(_db(manager)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            manager.check()
            if db.execute("SELECT 1 FROM development_reuse WHERE previous=?",(previous,)).fetchone():
                raise ValueError("stale permission")
            db.execute("INSERT INTO development_reuse VALUES (?,?,?,?,?,?)",
                       (revision,previous,goal,identifier,request["grant"],int(allow)))
        if allow:
            _publish_request(manager,request,revision,identifier)
        if manager.queue.publish:
            manager.queue.publish(dict(goalId=goal))
        return host.view(goal)


def _publish_request(manager, request, revision, identifier):
    _require(_authorized(manager,request,revision,identifier))
    folder = _folder(manager)
    folder.mkdir(mode=0o700,exist_ok=True)
    _require(not folder.is_symlink() and folder.is_dir())
    _publish(folder/(identifier+".json"),request)


def _stamp(folder, identifier):
    return tuple(path.lstat().st_ctime_ns if os.path.lexists(path) else None
                 for path in (folder/(identifier+ext) for ext in (".json",".sig",".reject")))


def refresh(manager, seen, publish):
    """AutoFlow consumes externally signed evidence once, including after a restart."""
    folder = _folder(manager)
    for goal, revision, identifier in active(manager):
        if not re.fullmatch("g-[a-f0-9]{10}",goal) or not re.fullmatch("[a-f0-9]{64}",identifier):
            continue
        stamp, failures = None, 0
        try:
            stamp = (revision,_stamp(folder,identifier))
            if seen.get(goal)==stamp:
                continue
            prior = seen.get(goal)
            if prior and len(prior)==3 and prior[0]==stamp:
                _, failures, next_try = prior
                if monotonic()<next_try:
                    continue
            with command(manager.wb,goal):
                request, current, ref, enabled = _bound(manager,goal)
                _require(enabled and current==revision and ref==identifier)
                if stamp[1][0] is None:
                    _publish_request(manager,request,revision,identifier)
                verdict = _decision(manager,request,revision,identifier,apply=True)
                service=getattr(getattr(manager,"wb",None),"text_service",None)
                if verdict=="waiting" and service is not None:
                    service.check_links(goal,identifier)
                seen[goal] = stamp
                if verdict!="waiting":
                    publish(dict(goalId=goal))
        except Busy:
            continue
        except (OSError, sqlite3.OperationalError, experience_verdict.TemporarilyUnavailable):
            # Retry once on the next tick, back off on persistent I/O trouble.
            # Each attempt rechecks authority and resumes only the same C transaction.
            delay = 0 if failures==0 else min(30, 2**min(failures,5))
            seen[goal] = (stamp,failures+1,monotonic()+delay)
            if failures==0:
                logging.warning("Member reuse storage temporarily unavailable for %s",goal)
        except _ERRORS as exc:
            seen[goal] = stamp
            logging.warning("Experience confirmation for %s unavailable (%s)",goal,type(exc).__name__)
