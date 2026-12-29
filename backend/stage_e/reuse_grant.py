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
from .local_project import _publish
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


def describe(manager, goal, candidates, state):
    try:
        request, revision, identifier, enabled = _bound(manager,goal,candidates)
        status = "disabled" if identifier else "available"
        if enabled:
            try:
                status = _decision(manager,request,revision,identifier)
            except _ERRORS:
                status = "waiting"  # Remain stoppable even with an invalid or incomplete signature.
        state["learning"] = dict(status=status,revision=revision)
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
