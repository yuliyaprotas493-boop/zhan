"""Project an independently signed experience confirmation to C, never a delivery approval.

The caller reconstructs the full request and separately checks the owner's
grant. The reviewer key authenticates the external signer; C attribution
always comes from the bound, still-current review term.
"""
from contextlib import closing
import fcntl
from hashlib import sha256
import json
import os
import re
import sqlite3
from typing import Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from batch2_protocol import Refusal, digest
from .orchestrator import read_json
from .proposal_trace import key_for
from . import work_order


_DENIED = "EXPERIENCE_VERDICT_DENIED"


class TemporarilyUnavailable(Refusal):
    """Request is not authorized for use. The same signed transaction may be retried."""


def _require(ok):
    if not ok:
        raise Refusal(_DENIED)


def _signed(manager, request, signature):
    _require(type(request) is dict and type(signature) is bytes and len(signature) == 64)
    raw = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    req = json.loads(raw)
    commissioned = getattr(manager, "commissioned", False)
    _require(req["protocol"] == (work_order.REUSE if commissioned else "zhan.control-reuse.v1")
             and req["action"] == "confirm"
             and re.fullmatch("g-[0-9a-f]{10}", req["goal"])
             and (req["unit"]=="handoff.engineering" if commissioned else re.fullmatch("proposal-[12]-[1-4]", req["unit"]))
             and re.fullmatch("[0-9a-f]{64}", req["grant"]) and req["project"] == manager.ref)
    trusted = manager.host.trusted_reviewer
    _require(type(trusted) is dict and set(trusted) == {"member", "family", "instance", "public_key"}
             and all(type(v) is str and v.strip() for v in trusted.values())
             and re.fullmatch("[0-9a-f]{64}", trusted["public_key"]) and trusted == req["reviewer"]
             and manager.config["reviewer"] == digest(trusted))
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(trusted["public_key"])).verify(signature, raw)
    rid = sha256(raw).hexdigest()
    source = "independent-review://" + ("engineering-reuse/" if commissioned else "control-reuse/") + rid
    evidence = [dict(kind=kind, ref=source+"/"+kind, sha256=checksum) for kind, checksum in (
        ("request", rid), ("signature", sha256(signature).hexdigest()), ("reviewer", digest(trusted)))]
    return req, source, evidence


def _guard(manager, req, authorize):
    _require(authorize() is True and manager.check() is True)
    goal, eid, seat = req["goal"], req["experience"], req["seat"]
    mandate = manager.mandate(goal)
    team = mandate["team"]
    holder = seat["holder"]
    commissioned = req["protocol"] == work_order.REUSE
    _require(manager.current(mandate) and mandate["body"]["project"] == manager.ref == req["project"]
             and manager.host.trusted_reviewer == req["reviewer"] and digest(seat) == digest(team["review"])
             and seat["seat"] == "core.review" and seat["available"] is True and seat["term"]
             and team["engineering" if commissioned else "decision"]["holder"] == req["author"]
             and all(s["holder"] not in (holder, req["reviewer"]["member"])
                     for role, s in team.items() if role != "review"))
    member = manager.registry.get_member(holder)
    _require(member["kind"] == "formal" and member["status"] == "active")
    path = manager.wb.gdir(goal)/"acceptance.json"
    _require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    accepted = read_json(path)
    iid = (digest([work_order.ENGINE, digest(mandate), req["unit"], digest(accepted["binding"])])
           if commissioned else key_for(manager, goal, req["unit"])["invocation_id"])
    _require(type(manager.host.rehearsal) is bool and accepted["pending"] is False and accepted["binding"]["goal"] == goal
             and accepted["binding"]["rehearsal"] is manager.host.rehearsal
             and accepted["authorExperience"][iid] == eid)
    return iid


def _origin(db, manager, req, iid, exp):
    unit, goal = req["unit"], req["goal"]
    commissioned = req["protocol"] == work_order.REUSE
    event, model, tags = (("handoff", work_order.ENGINE, [unit, work_order.ENGINE]) if commissioned else
                          ("receipt", manager.model, ["local.code.proposal", "proposal.decision"]))
    origin, = db.execute("""SELECT * FROM responsibility_facts WHERE project_id=? AND goal_ref=?
        AND unit_ref=? AND event_type=?""", (exp["project_id"], goal, unit, event))
    _require(exp["model_scope"] == model and exp["applies_to"] == tags
             and origin["source_system"] == "stage-e" and origin["member_id"] == req["author"]
             and origin["model_id"] == model and origin["runtime_id"] == iid and not origin["late"]
             and json.loads(origin["evidence_json"]) == exp["evidence"])
    if commissioned:
        task, = db.execute("SELECT * FROM assignments WHERE assignment_id=?", (origin["assignment_id"],))
        _require(task["authority_ref"] == "accepted-handoff."+iid and task["status"] == "ended"
                 and task["member_id"] == req["author"] and json.loads(task["scope_json"]) == ["read"]
                 and origin["outcome"] == "accepted" and origin["source_ref"] == f"stage-e://{goal}/handoff/{iid}"
                 and len(exp["evidence"]) == 2 and exp["evidence"][0]["sha256"] == req["receipt"])
    else:
        _require(origin["outcome"] == "succeeded" and len(exp["evidence"]) == 1
                 and origin["source_ref"] == f"stage-e://{goal}/runtime/receipts/{iid}"
                 and exp["evidence"][0]["kind"] == "task_receipt"
                 and exp["evidence"][0]["ref"] == origin["source_ref"])


def _state(manager, req, iid, prefix, authority, source, evidence):
    """Read one consistent snapshot; only valid prefixes of the four writes can resume."""
    store = manager.registry
    eid, holder, goal = req["experience"], req["seat"]["holder"], req["goal"]
    project = manager.host.scope["project_id"]
    unit = req["unit"]
    with closing(store._connect()) as db:
        db.execute("BEGIN")
        raw = db.execute("SELECT * FROM experiences WHERE experience_id=?", (eid,)).fetchone()
        _require(raw and store._experience_review_target(raw) == req["target"])
        exp = store._experience(raw)
        _require(exp["status"] in ("candidate", "confirmed") and exp["correction_of"] is None
                 and exp["member_id"] == req["author"] and exp["project_id"] == project
                 and exp["outcome"] == "useful")
        _origin(db,manager,req,iid,exp)
        tasks = db.execute("SELECT * FROM assignments WHERE substr(authority_ref,1,?)=?",
                           (len(prefix), prefix)).fetchall()
        facts = db.execute("""SELECT * FROM responsibility_facts
            WHERE (source_system='independent-review' AND source_ref=?) OR assignment_id=?""",
            (source, tasks[0]["assignment_id"] if tasks else None)).fetchall()
        reviews = db.execute("SELECT * FROM experience_reviews WHERE experience_id=?", (eid,)).fetchall()
        candidate = exp["status"] == "candidate"
        if not tasks:
            _require(candidate and not facts and not reviews)
            return "assign", None, None
        task, = tasks
        aid = task["assignment_id"]
        _require(task["authority_ref"] == authority and task["project_id"] == project
                 and task["goal_ref"] == goal and task["unit_ref"] == unit and task["member_id"] == holder
                 and task["seat_id"] is None and json.loads(task["scope_json"]) == ["review"]
                 and task["status"] in ("active", "ended")
                 and (task["status"] == "ended") == (task["ended_at"] is not None))
        if not facts:
            _require(candidate and not reviews and task["status"] == "active")
            return "record", aid, None
        fact, = facts
        fid = fact["fact_id"]
        _require(fact["assignment_id"] == aid and fact["member_id"] == holder and fact["project_id"] == project
                 and fact["goal_ref"] == goal and fact["unit_ref"] == unit and fact["event_type"] == "review"
                 and fact["outcome"] == "accepted" and not fact["late"]
                 and fact["source_system"] == "independent-review" and fact["source_ref"] == source
                 and json.loads(fact["detail_json"]) == dict(req["target"], reviewer_member_id=holder)
                 and json.loads(fact["evidence_json"]) == evidence)
        if candidate:
            _require(not reviews and task["status"] == "active")
            return "confirm", aid, fid
        review, = reviews
        _require(review["decision"] == "confirm" and review["reviewer_member_id"] == holder
                 and review["evidence_fact_id"] == fid and review["reason_ref"] == authority
                 and review["confidence_bps"] == exp["confidence_bps"])
        return ("done" if task["status"] == "ended" else "end"), aid, fid


def _run(manager, request, signature, authorize, write):
    fd = None
    try:
        req, source, evidence = _signed(manager, request, signature)
        goal, eid, holder = req["goal"], req["experience"], req["seat"]["holder"]
        store, project = manager.registry, manager.host.scope["project_id"]
        prefix = "reuse." + digest(eid) + "."
        authority = prefix + digest(evidence)
        if write:
            _require(authorize() is True)
            # Distinct from the owner's .command.lock and the whole-queue lease.
            fd = os.open(manager.wb.gdir(goal), os.O_DIRECTORY | os.O_NOFOLLOW)
            fcntl.flock(fd, fcntl.LOCK_EX)
        if req["protocol"] == work_order.REUSE:
            # The signature covers facts, not just an arbitrary list of hashed names.
            from .engineering_memory import review_request
            _require(authorize() is True and digest(req) == digest(dict(
                review_request(manager,goal),grant=req["grant"])))
        for _ in range(5):
            iid = _guard(manager, req, authorize)
            step, aid, fid = _state(manager, req, iid, prefix, authority, source, evidence)
            _require(authorize() is True)
            if step == "done":
                return fid
            _require(write)
            if step == "assign":
                store.assign_task(holder, project, goal, unit_ref=req["unit"], authority_ref=authority,
                                  scope=["review"])
            elif step == "record":
                store.record_review(aid, project_id=project, goal_ref=goal, unit_ref=req["unit"],
                                    **req["target"], verdict="accepted", source_ref=source, evidence=evidence)
            elif step == "confirm":
                store.review_experience(eid, holder, decision="confirm", review_fact_id=fid, reason_ref=authority)
            else:
                store.end_assignment(aid, reason_ref=authority)
        raise Refusal(_DENIED)
    except (OSError, sqlite3.OperationalError):
        raise TemporarilyUnavailable(_DENIED) from None
    except (InvalidSignature, Refusal, TypeError, ValueError, AttributeError, KeyError, IndexError,
            RuntimeError, sqlite3.Error):
        raise Refusal(_DENIED) from None
    finally:
        if fd is not None:
            os.close(fd)


def apply(manager, request: dict, signature: bytes, *, authorize: Callable[[], bool]) -> str:
    """Complete or resume a signed confirmation. No external identity is enrolled as a member."""
    return _run(manager, request, signature, authorize, True)


def verify(manager, request: dict, signature: bytes, *, authorize: Callable[[], bool]) -> str:
    """Read back only a fully closed, currently authorized confirmation."""
    return _run(manager, request, signature, authorize, False)
