"""History only. A closed member record never becomes a project grant.

The original confirmation is signed. The subsequent retraction is a separate
independent-review fact in the member ledger, not a second signature.
"""
from contextlib import closing
import json
import re
from time import time

from cryptography.exceptions import InvalidSignature

from batch2_protocol import Refusal, digest
from members.common import _identifier, _refs
from . import development_learning as learning, experience_verdict as verdict, reuse_grant as grant
from .development_intake import _db
from .local_project import read_only_records
from .orchestrator import read_json
from .project_sources import read_source


def _require(ok):
    if not ok:
        raise Refusal("REUSE_HISTORY_INCOMPLETE")


def _review(db, project, req, row, outcome):
    """Require a distinct, closed, review-only assignment for each ledger event."""
    holder = req["seat"]["holder"]
    fact, = db.execute("SELECT * FROM responsibility_facts WHERE fact_id=?", (row["evidence_fact_id"],))
    task, = db.execute("SELECT * FROM assignments WHERE assignment_id=?", (fact["assignment_id"],))
    _require(row["reviewer_member_id"] == holder == task["member_id"] == fact["member_id"]
             and fact["goal_ref"] == task["goal_ref"] == req["goal"]
             and fact["project_id"] == task["project_id"] == project
             and fact["unit_ref"] == task["unit_ref"] and fact["unit_ref"] in (None, req["unit"])
             and fact["event_type"] == "review" and fact["source_system"] == "independent-review"
             and fact["source_ref"].startswith("independent-review://") and not fact["late"]
             and fact["outcome"] == outcome and fact["related_member_id"] is None and fact["fence"] is None
             and json.loads(fact["detail_json"]) == dict(req["target"], reviewer_member_id=holder)
             and task["status"] == "ended" and task["seat_id"] is None and task["predecessor_id"] is None
             and json.loads(task["scope_json"]) == ["review"]
             # record_task_fact samples recorded_at before the default occurred_at.
             and task["started_at"] <= fact["recorded_at"] <= row["at"] <= task["ended_at"] <= time()
             and task["started_at"] <= fact["occurred_at"] <= row["at"])
    _identifier(row["reason_ref"], "review reason")
    # A status bit alone does not close the mandate. Check the member's
    # independently stored assignment event, without exporting its reason.
    ended, = db.execute("""SELECT detail_json FROM member_events
        WHERE member_id=? AND event_type='ended' AND at=? AND source_ref=?
        AND json_extract(detail_json,'$.assignment_id')=?""",
        (holder,task["ended_at"],row["reason_ref"],task["assignment_id"]))
    _require(json.loads(ended[0]) == {"assignment_id":task["assignment_id"]})
    return task, fact, _refs(json.loads(fact["evidence_json"]))


def _records(manager, req, iid, spec, source, evidence):
    """Replay immutable inputs in a single read snapshot, without querying live eligibility."""
    store, eid = manager.registry, req["experience"]
    with closing(store._connect()) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        raw, = db.execute("SELECT * FROM experiences WHERE experience_id=?", (eid,))
        exp = store._experience(raw)
        _require(exp["status"] == "retracted" and exp["correction_of"] is None
                 and exp["confidence_bps"] == 0 and exp["outcome"] == "useful"
                 and exp["member_id"] == req["author"] != req["seat"]["holder"]
                 and exp["project_id"] == manager.host.scope["project_id"]
                 and all(exp[k] == v for k,v in spec.items()))
        verdict._origin(db, manager, req, iid, exp)
        first, last = db.execute("""SELECT * FROM experience_reviews
            WHERE experience_id=? ORDER BY rowid""", (eid,))
        _require(first["decision"] == "confirm" and last["decision"] == "retract"
                 and last["confidence_bps"] == 0 and last["at"] == exp["updated_at"]
                 and exp["created_at"] <= first["at"] <= last["at"] <= time()
                 and int(first["at"]*1000) >= req["seat"]["startedMs"])
        # retract_experience zeros the confidence. Only the original confirmation
        # row can supply the pre-retraction value for the exact signed digest.
        original = dict(raw, confidence_bps=first["confidence_bps"])
        _require(store._experience_review_target(original) == req["target"])
        approved, original_fact, proof = _review(db, exp["project_id"], req, first, "accepted")
        closed, withdrawal, refs = _review(db, exp["project_id"], req, last, "rejected")
        authority = "reuse." + digest(eid) + "." + digest(evidence)
        _require(original_fact["source_ref"] == source and original_fact["unit_ref"] == req["unit"]
                 and proof == evidence and first["reason_ref"] == approved["authority_ref"] == authority
                 and approved["assignment_id"] != closed["assignment_id"]
                 and approved["ended_at"] <= closed["started_at"]
                 and authority not in (closed["authority_ref"],last["reason_ref"])
                 and withdrawal["source_ref"] != source and refs != evidence
                 and any(v["ref"] == withdrawal["source_ref"] or
                         v["ref"].startswith(withdrawal["source_ref"]+"/") for v in refs))
        return dict(confirmedMs=int(first["at"]*1000), retractedMs=int(last["at"]*1000),
                    retractionTag=digest([last["review_id"],withdrawal["fact_id"],refs,last["reason_ref"]])[:12])


def _owner_log(manager, req, head):
    """An older signature must belong to this exact owner's original series of choices."""
    unsigned = req.copy()
    permission = unsigned.pop("grant")
    prior, enabled, last = digest(["unasked", unsigned]), 0, None
    with closing(_db(manager,read_only=True)) as db:
        rows = db.execute("""SELECT revision,previous,request,grant_id,enabled FROM development_reuse
                             WHERE goal=? ORDER BY rowid""", (req["goal"],))
        for row in rows:
            enabled = 1-enabled
            new = digest([prior,head[1],"allow" if enabled else "stop"])
            _require(row == (new,prior,head[1],permission,enabled))
            prior = new
            last = (prior,head[1],permission,enabled)
    _require(head == last)


def _details(manager, goal, record, mandate, iid, spec, head):
    revision, rid, permission, _ = head
    folder = grant._folder(manager)
    _require(re.fullmatch("[a-f0-9]{64}", rid))
    stamp = grant._stamp(folder,rid)
    _require(stamp[0] and stamp[1] and stamp[2] is None)
    raw = read_source(folder,dict(path=rid+".json",sha256=rid),65536)
    req, source, proof = verdict._signed(manager,json.loads(raw),grant._signature(folder/(rid+".sig")))
    _require(grant.serialized(req) == raw and req["goal"] == goal and req["grant"] == permission
             and req["experience"] == record["authorExperience"][iid] and req["scope"] == manager.host.scope
             and req["mandate"] == digest(mandate) and req["capsule"] == record["binding"]["capsule"]
             and req["receipt"] == spec["evidence"][0]["sha256"] and req["rehearsal"] is False
             and req["method"] == spec["method"] and req["conditions"] == spec["conditions"])
    _owner_log(manager,req,head)
    def unchanged():
        return grant._head(manager,goal) == head and grant._stamp(folder,rid) == stamp
    _require(verdict._guard(manager,req,unchanged) == iid)
    times = _records(manager, req, iid, spec, source, proof)
    info = grant._evidence(manager,req,revision,rid,"blocked","retracted")
    _require(unchanged())
    return dict(info,**times)


@read_only_records()
def describe(manager, goal, candidates, state):
    """Called only after the live request builder refused the retained experience."""
    if (not candidates or state.get("accepted") is not True or state.get("verified") is not True
            or state.get("pending") is not False or manager.check() is not True or manager.host.rehearsal is not False):
        return
    head = grant._head(manager,goal)
    if not head:
        return
    kind = "handoff.engineering" if manager.commissioned else "proposal.decision"
    iid, = [key for key,spec in candidates.items() if kind in spec["applies_to"]]
    path = manager.wb.gdir(goal)/"acceptance.json"
    _require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    record = read_json(path)
    saved = record["authorExperience"]
    _require(saved.keys() == candidates.keys() and len(set(saved.values())) == len(saved))
    item = manager.registry.get_experience(saved[iid])
    if item["status"] != "retracted":
        return
    _require(item["project_id"] == manager.host.scope["project_id"] == candidates[iid]["project_id"]
             and item["member_id"] == candidates[iid]["member_id"] and manager.check() is True)
    meta = manager.wb.meta(goal)
    mandate = learning._accepted(manager.host,meta,record,False)
    try:
        info = _details(manager,goal,record,mandate,iid,candidates[iid],head)
    except (*grant._ERRORS,InvalidSignature,OverflowError):
        info = None
    _require(grant._head(manager,goal) == head and manager.check() is True
             and manager.registry.get_experience(saved[iid]) == item
             and learning._accepted(manager.host,meta,record,False) == mandate)
    state["learning"] = dict(status="blocked", revision=head[0])
    if info is not None:
        state["learningEvidence"] = info
    else:
        state.pop("learningEvidence",None)
