"""Read-only, project-local recall of one independently confirmed control comparison.

A caller must separately authorize reuse for the new mandate. Store its small
projection for historical replay; recheck live eligibility before new use.
"""
from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3

from batch2_protocol import Refusal, digest
from . import development_learning as learning
from .interaction_map import controls
from .intent_route import _ACTION, _choices, _SKIP
from .offline_inference import decode
from .orchestrator import read_json
from .proposal_trace import check_call, key_for


_DENIED = "DEVELOPMENT_RECALL_DENIED"


def _require(ok):
    if not ok:
        raise Refusal(_DENIED)


def _operation(row):
    return _ACTION.get(row.label.split(" ", 1)[0].lower())


def _control(entry, rows, paths, files):
    _require(type(entry) is int and 1 <= entry <= len(rows))
    _require(paths == dict(enumerate(sorted(files), 1)) and controls(paths, files) == rows)
    control = rows[entry-1]
    operation = _operation(control)
    actions = [_operation(r) for r in rows]
    # by_action must genuinely have a second comparison to save.
    _require(operation and len(set(actions) - {None}) > 1 and actions.count(operation) > 1)
    choices = _choices(rows, paths, files)
    _require(entry in choices.values())
    content = [[path, sha256(files[path].encode()).hexdigest()] for path in paths.values()]
    coordinates = [control.file, control.first, control.last, control.label, control.binding]
    return operation, digest([content, entry, coordinates])


def match(hint, wish, operation, subject, rows, paths, files):
    """Pure match against a trusted projection. Zero means perform the normal comparison."""
    try:
        _require(type(hint) is dict and set(hint) == {"entry", "operation", "subjectHash", "controlHash", "sourceHash"})
        _require(re.fullmatch("[0-9a-f]{64}", hint["sourceHash"]))
        _require(type(subject) is str and 1 <= len(subject) <= 80 and subject == subject.strip()
                 and any(c.isalnum() for c in subject) and subject in wish
                 and digest([hint["sourceHash"], subject]) == hint["subjectHash"])
        action, seal = _control(hint["entry"], rows, paths, files)
        _require(action == hint["operation"] == operation and seal == hint["controlHash"])
        # Do not override a different or ambiguous visible object with a previous choice.
        for i, row in enumerate(rows, 1):
            if i != hint["entry"] and _operation(row) == action:
                _require(subject.casefold() not in row.label.partition(" ")[2].casefold())
        return hint["entry"]
    except (Refusal, ValueError, AttributeError, TypeError, KeyError, IndexError):
        return 0


def _confirmed(registry, goal, eid, expected):
    """Bind C's current status, candidate digest and actual review fact in one snapshot."""
    with closing(registry._connect()) as db:
        db.execute("BEGIN")
        raw = db.execute("SELECT * FROM experiences WHERE experience_id=?", (eid,)).fetchone()
        _require(raw and raw["status"] == "confirmed" and learning._matches(registry._experience(raw), expected))
        target = registry._experience_review_target(raw)
        rows = db.execute("SELECT * FROM experience_reviews WHERE experience_id=?", (eid,)).fetchall()
        _require(len(rows) == 1)
        review = rows[0]
        _require(review["decision"] == "confirm" and review["confidence_bps"] == raw["confidence_bps"])
        reviewer = review["reviewer_member_id"]
        fact = db.execute("SELECT * FROM responsibility_facts WHERE fact_id=?", (review["evidence_fact_id"],)).fetchone()
        _require(fact and reviewer != raw["member_id"] and fact["member_id"] == reviewer
                 and fact["event_type"] == "review" and fact["source_system"] == "independent-review"
                 and fact["outcome"] == "accepted" and fact["goal_ref"] == goal
                 and fact["project_id"] == raw["project_id"] and not fact["late"]
                 and json.loads(fact["detail_json"]) == dict(target, reviewer_member_id=reviewer))
        duty = db.execute("""SELECT a.scope_json FROM assignments a JOIN members m USING(member_id)
            WHERE a.assignment_id=? AND a.member_id=? AND a.project_id=? AND m.member_kind='formal'""",
            (fact["assignment_id"], reviewer, raw["project_id"])).fetchone()
        _require(duty and "review" in json.loads(duty["scope_json"]))
        return digest([eid, target, reviewer, review["review_id"], fact["fact_id"],
                       fact["source_ref"], json.loads(fact["evidence_json"])])


def _guard(manager, authorize):
    _require(authorize() is True and manager.check() is True)
    host = manager.host
    grant = read_json(host.root.parent/"authority.json")
    _require(type(host.rehearsal) is bool and grant["rehearsal"] is host.rehearsal
             and (host.rehearsal or getattr(manager.wb, "trial", None) is None))


def _projection(manager, goal, eid, authorize, *, inspect_only=False, candidates=None):
    _require(type(goal) is str and re.fullmatch("g-[a-f0-9]{10}", goal) and type(eid) is str and eid)
    _guard(manager, authorize)
    host, wb = manager.host, manager.wb
    mandate = manager.mandate(goal)
    _require(mandate["body"]["project"] == manager.ref and mandate.get("authorVersion", 1) >= 7)
    record = read_json(wb.gdir(goal)/"acceptance.json")
    _require(record["pending"] is False and record["binding"]["rehearsal"] is host.rehearsal)
    saved = record["authorExperience"]
    iid, = [k for k, v in saved.items() if v == eid]
    meta = wb.meta(goal)
    expected = candidates if inspect_only and candidates is not None else learning._candidates(host, meta, record, False)
    spec = expected[iid]
    _require(saved.keys() == expected.keys() and spec["member_id"] == mandate["team"]["decision"]["holder"]
             and spec["project_id"] == host.scope["project_id"] and spec["model_scope"] == manager.model
             and spec["applies_to"] == ["local.code.proposal", "proposal.decision"] and spec["outcome"] == "useful")
    if inspect_only:
        _require(learning._matches(manager.registry.get_experience(eid),spec))
        confirmation = None
    else:
        confirmation = _confirmed(manager.registry, goal, eid, spec)

    # Use only the final, independently replayed entry response. Earlier action
    # guesses, rejected attempts and inferred defaults are not entry comparisons.
    plan = host.plan(meta["proposal"]["units"][0]["run"]["input"]["plan_ref"])
    proposal = host.resolve(plan["proposal"])
    attempt = proposal["round"]
    keys = [key_for(manager, goal, f"proposal-{attempt}-{n}") for n in range(1, 5)]
    key, = [k for k in keys if k["invocation_id"] == iid]
    result, proof = check_call(manager, mandate, key)
    _require(result["status"] == "succeeded" and proof["sha256"] == spec["evidence"][0]["sha256"])
    request = json.loads(host.resolve(proof["context"])["text"])
    reply = decode(result["raw"])
    _require(set(reply) == {"entry", "subject", "understanding"})
    files = manager.queue._materials()
    paths = dict(enumerate(sorted(files), 1))
    rows = controls(paths, files)
    # Resolve the exact display choice even on pre-v12 records without a stored selection.
    options = {f"{label} #{i}": index for i, ((label, _), index) in
               enumerate(_choices(rows, paths, files).items(), 1)}
    _require(request["schema"]["properties"]["entry"]["enum"] == [*options, _SKIP])
    entry = options[reply["entry"]]
    subject = reply["subject"].strip()
    action, seal = _control(entry, rows, paths, files)
    if mandate["authorVersion"] >= 12:
        _require(proposal["result"]["selection"] == dict(entry=entry, subject=subject,
                                                         understanding=reply["understanding"].strip()))
    origin = digest([manager.ref, goal, eid, confirmation, digest(mandate), record["binding"], plan["trial"], proof])
    hint = dict(entry=entry, operation=action, subjectHash=digest([origin, subject]), controlHash=seal, sourceHash=origin)
    _require(match(hint, mandate["body"]["text"], action, subject, rows, paths, files) == entry)
    _require(learning._accepted(host, meta, record, False) == mandate)
    _guard(manager, authorize)
    if inspect_only:
        # This is evidence for the reviewer, never a hint for the next task.
        return dict(unit=key["unit_id"], trial=plan["trial"], capsule=record["binding"]["capsule"],
                    entry=entry, operation=action, controlHash=seal, receipt=proof["sha256"],
                    method=spec["method"], conditions=spec["conditions"])
    _require(_confirmed(manager.registry, goal, eid, spec) == confirmation)
    return hint


def reviewable(manager, goal, candidates=None):
    """Only one retained entry-comparison call may be proposed for a separate decision."""
    record = read_json(manager.wb.gdir(goal)/"acceptance.json")
    if candidates is None:
        candidates = learning._candidates(manager.host, manager.wb.meta(goal), record, False)
    matches = [iid for iid,spec in candidates.items() if "proposal.decision" in spec["applies_to"]]
    _require(len(matches)==1)
    eid = record["authorExperience"][matches[0]]
    return eid, _projection(manager, goal, eid, manager.check, inspect_only=True, candidates=candidates)


def projection(manager, source_goal, experience_id, *, authorize):
    """Fail closed without returning any source text, path, model response or personal identifier."""
    try:
        return _projection(manager, source_goal, experience_id, authorize)
    except (Refusal, ValueError, TypeError, AttributeError, KeyError, OSError, RuntimeError,
            IndexError, ImportError, sqlite3.Error):
        raise Refusal(_DENIED) from None
