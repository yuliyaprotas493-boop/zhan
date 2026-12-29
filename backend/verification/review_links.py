"""Read one owner-authorized record of co-edited files, never infer dependencies or authorize work."""
from datetime import datetime
import os
import re
import sqlite3
import stat

from batch2_protocol import Refusal
from members.learning import LearningMixin
from stage_e import change_proof, work_order
from stage_e.change_archive import archive
from stage_e.continuity.resume import load_latest
from stage_e.decision_costs import _reader, ReadOverlap, stable_read
from stage_e.engineering_memory import _lessons
from stage_e.project_acceptance import _passed
from stage_e.project_sources import MAX_TEXT, safe_path
from stage_e.work_site import materials, record
from .delivery_packet import _Order
from .review_packet import check_tree, pretty, stage_digest
from .review_sources import HEX, checksum, digest, directory, encode, parse, read, require

_UNIT = "handoff.engineering"


def _capsule(site, meta):
    """Confine the existing chain reader to regular files in this goal."""
    root = directory(site.folder / "continuity")
    head = parse(read(root / "HEAD", 1024))
    capsule, seq = meta["capsule"]["integrity"], meta["capsule"]["seq"]
    require(HEX.fullmatch(capsule) and type(seq) is int and seq > 0
            and head == dict(integrity=capsule, seq=seq, capsule=f"{seq:06d}-{capsule}.json"))
    files = list(directory(root / "capsules").glob("*-*.json")) + [root / "ledger.jsonl"]
    index = root / "archive/index.jsonl"
    if os.path.lexists(index):
        for line in read(index).splitlines():
            name = parse(line)["file"]
            require(re.fullmatch(r"[0-9]{6,}-[a-f0-9]{64}\.json\.gz", name))
            files.append(index.parent / name)
    for path in files:
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 32 << 20)
    sealed = load_latest(root)
    require(sealed["integrity"] == capsule and sealed["goal_id"] == site.goal
            and sealed["goal"]["text"] == meta["text"] and sealed["workbench"]["status"] == "completed")
    return sealed


def _accepted(site, meta):
    sealed = _capsule(site, meta)
    report = parse(read(site.folder / "verification-report.json", 32 << 20))
    accepted = parse(read(site.folder / "acceptance.json"))
    artifacts = {k: stage_digest(v["artifacts"]) for k, v in meta["receipts"].items()}
    binding = dict(goal=site.goal, capsule=sealed["integrity"], rehearsal=False, artifacts=artifacts)
    require(_passed(report, sealed["integrity"]) and
            (report.get("ownerRequested") is True or report.get("automaticDeliveryCheck") is True)
            and all(v["artifact_digest"] == artifacts[k] for k, v in meta["receipts"].items())
            and accepted.keys() == {"at", "binding", "experience", "authorExperience", "pending"}
            and type(accepted["experience"]) is dict and type(accepted["authorExperience"]) is dict
            and accepted["pending"] is False and datetime.fromisoformat(accepted["at"]).tzinfo is not None
            and encode(accepted["binding"]) == encode(binding))
    return accepted, sealed


def _receipts(site, meta, records):
    """Bind the signed runtime checks to the results retained on this goal."""
    checks = {}
    for name, raw in records.items():
        if name.startswith("review/") and name.endswith(".json"):
            check = parse(raw)["check"]
            checks[check["key"]["unit_id"]] = check  # verify already compared successive waves.
    for row in meta["delegation"]["history"]:
        uid = row["unit_id"]
        check = checks[uid]
        key = check["key"]
        result = meta["receipts"][uid]
        iid = key["invocation_id"]
        path = site.private / "units" / digest(key) / "runtime/receipts" / (iid + ".json")
        raw = read(path)
        require(checksum(raw) == check["receipt_sha256"] and result["status"] == "succeeded"
                and result["unitId"] == uid and result["invocationId"] == iid
                and result["capabilityId"] == "fn.fs.write" and result["performedBy"] == row["member_id"]
                and row["artifact_digest"] == result["artifact_digest"]
                and all(encode(result[k]) == encode(v) for k, v in row["receiver"].items()))


def _delivery(site):
    order = _Order(site.work, site.goal)
    accepted, sealed = _accepted(site, order.meta)
    trial, records = order.trials_for_goal(site.reviewer)
    require(2 <= len(trial["outputs"]) <= 4 and trial["baseline"] == site.ref
            and trial["scope"] == site.scope and trial["round"] == site.latest()
            and trial["submission"]["mandate"] == digest(site.mandate)
            and site.trial(trial["round"])[1] == records["trial.json"])
    order.reviews_for_goal(trial, site.reviewer, records)
    originals = materials(site.source, site.sources, sealed=True)
    outputs = sorted(trial["outputs"])
    expected = {f"file-{i}": path for i, path in enumerate(outputs, 1)}
    expected["index"] = "manifest.json"
    root = site.folder / "files"
    pairs, artifacts = {}, []
    for uid, output in expected.items():
        rel = f"work/{site.goal}/" + safe_path(output)
        data = read(root / rel, MAX_TEXT)
        if uid == "index":
            require(data == pretty(trial["outputs"]))
        else:
            name = output.removeprefix("candidate/")
            require(output == "candidate/" + name and checksum(data) == trial["outputs"][output])
            pairs[name] = originals[name], data
        art = dict(path=rel, bytes=len(data), sha256=checksum(data))
        require(encode(order.meta["receipts"][uid]["artifacts"]) == encode([art]))
        artifacts.append(dict(art, role="unit-output", present=True))
    check_tree(root, [a["path"] for a in artifacts])
    require(sorted(map(encode, sealed["artifacts"])) == sorted(map(encode, artifacts)))
    records["changes.zip"] = archive(pairs, order.plan["trial"])
    result = change_proof.verify(records, site.reviewer)
    require(result["goal"] == site.goal and result["trial"] == order.plan["trial"]
            and all(row["before"] != row["after"] for row in result["files"]))
    _receipts(site, order.meta, records)
    entry = record(site.work, "proposal", order.plan["proposal"])
    return accepted, trial, entry, result


def _closed(db, site, authority, holder, scope):
    """Both custody and confirmation are attributed, ended, single-purpose tasks."""
    task, = db.execute("""SELECT * FROM assignments WHERE authority_ref=? OR
                       (project_id=? AND goal_ref=? AND unit_ref=? AND member_id=?)""",
                       (authority, site.scope["project_id"], site.goal, _UNIT, holder)).fetchall()
    require(task["authority_ref"] == authority and task["project_id"] == site.scope["project_id"]
            and task["goal_ref"] == site.goal
            and task["unit_ref"] == _UNIT and task["member_id"] == holder
            and task["seat_id"] is None and task["predecessor_id"] is None
            and task["status"] == "ended" and task["ended_at"] is not None
            and parse(task["scope_json"]) == [scope])
    event = "handoff" if scope == "read" else "review"
    fact, = db.execute("""SELECT * FROM responsibility_facts WHERE assignment_id=? OR
                       (project_id=? AND goal_ref=? AND unit_ref=? AND event_type=?)""",
                       (task["assignment_id"], task["project_id"], site.goal, _UNIT, event)).fetchall()
    require(fact["assignment_id"] == task["assignment_id"]
            and all(fact[k] == task[k] for k in ("project_id", "goal_ref", "unit_ref", "member_id"))
            and fact["late"] == 0 and fact["fence"] is None and fact["related_member_id"] is None)
    return fact


def _handoff(db, site, accepted, trial, entry, result, confirmed):
    goal, project = site.goal, site.scope["project_id"]
    team = site.mandate["team"]
    author = team["engineering"]
    receipt = digest(accepted["binding"])
    mandate = digest(site.mandate)
    iid = digest([work_order.ENGINE, mandate, _UNIT, receipt])
    saved = accepted["authorExperience"]
    require(saved.keys() == {iid, digest([work_order.ENGINE, mandate, "handoff.knowledge", receipt])}
            and len(set(saved.values())) == 2)
    eid = saved[iid]
    fact = _closed(db, site, "accepted-handoff." + iid, author["holder"], "read")
    source = f"stage-e://{goal}/handoff/{iid}"
    evidence = [dict(kind="engineering_submission", ref=source, sha256=digest(trial["submission"])),
                dict(kind="owner_binding", ref=f"stage-e://{goal}/acceptance/binding", sha256=receipt)]
    details = dict(term=author["term"], role="engineering", trial=result["trial"], author=digest(site.engineer),
                   reviewer=digest(site.reviewer), mandate=mandate, round=result["round"])
    require(fact["event_type"] == "handoff" and fact["source_system"] == "stage-e"
            and fact["runtime_id"] == iid and fact["model_id"] == work_order.ENGINE
            and fact["outcome"] == "accepted" and fact["source_ref"] == source
            and parse(fact["evidence_json"]) == evidence and encode(parse(fact["detail_json"])) == encode(details))
    exp, = db.execute("SELECT * FROM experiences WHERE experience_id=?", (eid,)).fetchall()
    method = _lessons(entry, len(site.sources))[0][2]
    require(exp["member_id"] == author["holder"] and exp["project_id"] == project
            and exp["outcome"] == "useful" and exp["model_scope"] == work_order.ENGINE
            and exp["conditions"] == "仅限本项目同一授权快照与在任责任人。候选需另行确认。新任务须独立授权。"
            and exp["counterexamples"] == "共同修改不能证明文件相互依赖。不能据此自动改文件、派工或替代新的审核。"
            and exp["confidence_bps"] == 2000
            and exp["method"] == method and parse(exp["applies_to_json"]) == [_UNIT, work_order.ENGINE]
            and parse(exp["evidence_json"]) == evidence and exp["correction_of"] is None
            and exp["status"] == ("confirmed" if confirmed else "candidate"))
    return exp


def _owner(db, goal, request, rid):
    """Replay the owner choices, including stop and explicit reauthorization."""
    unsigned = request.copy()
    grant = unsigned.pop("grant")
    require(HEX.fullmatch(grant))
    head, enabled = digest(["unasked", unsigned]), 0
    for row in db.execute("""SELECT revision, previous, request, grant_id, enabled
                           FROM development_reuse WHERE goal=? ORDER BY rowid""", (goal,)):
        enabled = 1 - enabled
        previous, head = head, digest([head, rid, "allow" if enabled else "stop"])
        require(row == (head, previous, rid, grant, enabled))
    require(enabled == 1)


def _signature(site, request, rid, confirmed):
    folder = directory(site.private / "reuse-requests", private=True)
    signature = folder / (rid + ".sig")
    require(read(folder / (rid + ".json"), 65536) == encode(request)
            and not os.path.lexists(folder / (rid + ".reject")))
    if confirmed:
        raw = read(signature, 64)
        work_order.verify(site.reviewer, request, raw.hex())
        return raw
    require(not os.path.lexists(signature))


def _verdict(db, site, request, rid, signature, exp):
    eid = exp["experience_id"]
    prefix = "reuse." + digest(eid) + "."
    source = "independent-review://engineering-reuse/" + rid
    tasks = db.execute("SELECT authority_ref FROM assignments WHERE substr(authority_ref,1,?)=?",
                       (len(prefix), prefix)).fetchall()
    facts = db.execute("""SELECT fact_id FROM responsibility_facts
                        WHERE source_system='independent-review' AND source_ref=?""", (source,)).fetchall()
    reviews = db.execute("SELECT * FROM experience_reviews WHERE experience_id=?", (eid,)).fetchall()
    if signature is None:
        require(not tasks and not facts and not reviews)
        return
    evidence = [dict(kind=kind, ref=source + "/" + kind, sha256=value) for kind, value in (
        ("request", rid), ("signature", checksum(signature)), ("reviewer", digest(site.reviewer)))]
    authority = prefix + digest(evidence)
    holder = request["seat"]["holder"]
    require(len(tasks) == 1 and tasks[0][0] == authority)
    fact = _closed(db, site, authority, holder, "review")
    require(len(facts) == 1 and facts[0][0] == fact["fact_id"] and fact["event_type"] == "review"
            and fact["outcome"] == "accepted" and parse(fact["evidence_json"]) == evidence
            and parse(fact["detail_json"]) == dict(request["target"], reviewer_member_id=holder))
    review, = reviews
    require(review["decision"] == "confirm" and review["reviewer_member_id"] == holder
            and review["evidence_fact_id"] == fact["fact_id"] and review["reason_ref"] == authority
            and review["confidence_bps"] == exp["confidence_bps"])


def _match(site, request, exp, accepted, trial, result):
    names = sorted(row["path"] for row in result["files"])
    files = sorted(digest([site.ref, k, site.sources[k]]) for k in names)
    expected = dict(protocol=work_order.REUSE, action="confirm", goal=site.goal, project=site.ref,
                    scope=site.scope, rehearsal=False, experience=exp["experience_id"],
                    target=LearningMixin._experience_review_target(exp), reviewer=site.reviewer,
                    seat=site.mandate["team"]["review"], author=exp["member_id"], mandate=digest(site.mandate),
                    signing_means="I confirmed only the files changed together in this accepted version. "
                                  "No permission to execute, edit or accept.",
                    unit=_UNIT, trial=result["trial"], capsule=accepted["binding"]["capsule"],
                    receipt=digest(trial["submission"]), files=files, method=exp["method"],
                    conditions=exp["conditions"], grant=request["grant"])
    require(encode(expected) == encode(request))
    return names


@stable_read
def check(site, request: dict, *, confirmed: bool = False) -> list[str]:
    """Under the caller's shared goal lock, return only names for the same authorized project."""
    try:
        require(site.accepted is True and type(confirmed) is bool and type(request) is dict
                and request["goal"] == site.goal)
        site.current()
        rid = digest(request)
        with _reader(site.work / "goals/.requests.sqlite3") as ledger:
            _owner(ledger, site.goal, request, rid)
            signature = _signature(site, request, rid, confirmed)
            accepted, trial, entry, result = _delivery(site)
            with _reader(site.registry) as store:
                db = store.cursor()
                db.row_factory = sqlite3.Row
                exp = _handoff(db, site, accepted, trial, entry, result, confirmed)
                names = _match(site, request, exp, accepted, trial, result)
                _verdict(db, site, request, rid, signature, exp)
                site.current()
                require(signature == _signature(site, request, rid, confirmed))
        return names
    except ReadOverlap:
        raise
    except (Refusal, KeyError, TypeError, AttributeError, IndexError, ValueError, sqlite3.Error,
            RuntimeError, OSError, OverflowError, EOFError, StopIteration):
        raise ValueError("未能核实本版共同改动、签收或当前复用许可。") from None
