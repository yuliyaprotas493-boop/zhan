"""Unconfirmed methods for the actual authors of a signed, owner-accepted change."""
from datetime import datetime
from hashlib import sha256
import json
import sqlite3

from batch2_protocol import Refusal, digest
from .continuity.resume import load_latest
from .local_review import _request, verify_inventory
from .orchestrator import read_json
from .project_acceptance import _binding, _verified
from .project_sources import read_source
from .local_project import read_only_records
from .proposal_trace import key_for, responsible


def _require(ok):
    if not ok:
        raise Refusal("UNVERIFIED_AUTHOR_EXPERIENCE")


def _accepted(host, meta, record, pending):
    _require(hasattr(host, "changes"))
    gid = meta["goalId"]
    host._check_goal(gid)
    manager = host.changes
    mandate = manager.mandate(gid)
    directory = host.workbench.gdir(gid)
    path = directory / "acceptance.json"
    _require(meta["status"] == "completed" and meta == host.workbench.meta(gid)
             and manager.current(mandate) and manager.config["reviewer"] == digest(host.trusted_reviewer)
             and type(record) is dict and record.get("pending") is pending
             and set(record) - {"authorExperience"} == {"at", "pending", "binding", "experience"}
             and type(record["experience"]) is dict and digest(record["binding"]) == digest(_binding(host, meta))
             and datetime.fromisoformat(record["at"]).tzinfo is not None
             and path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
             and digest(read_json(path)) == digest(record))
    capsule = meta["capsule"]["integrity"]
    report = directory / "verification-report.json"
    _require(not report.is_symlink() and _verified(host, directory, capsule)
             and (not pending or read_json(report)["ownerRequested"] is True)
             and load_latest(directory / "continuity")["integrity"] == capsule)
    return mandate


def _authorship(host, meta):
    """Recheck existing, signed checks. Never issue a new review request on a read."""
    data = meta["delegation"]
    _require(meta["receipts"] and not data["pending"]
             and set(meta["receipts"]) == {u["id"] for u in meta["proposal"]["units"]})
    host.changes.validate_work(meta, meta["proposal"])
    folder = host.root / "review-requests"
    trace = None
    for rec in data["history"]:
        proof = rec["verification"]
        review = host.resolve(proof["review_ref"])
        ref = review["check_ref"]
        check = host.resolve(ref)
        key, payload, _ = _request(host, ref)
        name = sha256(payload).hexdigest()
        signature = bytes.fromhex(review["signature"])
        _require(rec["phase"] == "reviewed" and key["invocation_id"] == rec["invocation_id"]
                 and proof["history_ref"] == check["bundle"]["history_ref"]
                 and rec["review"]["approved"] is True
                 and rec["review"]["invocation_id"] == rec["invocation_id"]
                 and rec["review"]["reviewer_id"] == review["reviewer"]["member"]
                 and rec["review"]["artifact_digest"] == rec["artifact_digest"]
                 and meta["receipts"][rec["unit_id"]]["artifact_digest"] == rec["artifact_digest"]
                 and read_source(folder, dict(path=name + ".json", sha256=name), len(payload)) == payload
                 and read_source(folder, dict(path=name + ".sig", sha256=sha256(signature).hexdigest()), 64) == signature)
        # verify_inventory reconstructs proposal_trace.audit and independently compares
        # every candidate byte. D authenticates the review against the current member history.
        _require(verify_inventory(host, ref))
        verdict = host.evaluate(key, check["bundle"], review_ref=proof["review_ref"])
        _require(verdict["deliverable"] is True and verdict["review"] == "pass"
                 and (trace is None or trace == check["authorship"]))
        trace = check["authorship"]
    _require(trace)
    return trace


def _method(fields, change):
    # Project only the shape of the work. Never interpolate model or user text.
    if "edits" in fields:
        edits = change["edits"]
        files = len({e["path"] for e in edits})
        if len(edits) > files:
            return "同一文件改多处时，按原文位置逐项排除重叠，再合成一次替换。逐处对照差异，避免前一处改动挪动后一处。"
        if files > 1:
            return f"本版联动修改了 {files} 份文件。按授权清单逐份核对原文和输出，再对照汇总索引，防止漏改或多改。"
        if all(e["old"] in e["new"] for e in edits):
            return "补充现有逻辑时，保留原文作为唯一定位依据。检查新增内容的位置，核对回退差异是否只移除新增部分。"
        return "替换前先确认授权副本中原文只出现一次。只改目标区段，再从实写结果反查未变部分与回退差异。"
    if "locations" in fields:
        if "acceptance" in fields:
            count = len(change["acceptance"])
            return f"将改动位置与已有约束一起交给施工成员。本版列出 {count} 条验收条件，核对时逐条还原使用者能观察到的结果。"
        return "定位改动时先标出相关文件和行号，再让施工成员沿上下文核对已有逻辑。"
    if "operation" in fields:
        return "先独立确定使用者希望完成的动作，再核对可用的入口。不要因名称相近就假设作用相同。"
    if "entry" in fields:
        return "先从使用者想完成的操作辨认已有入口，核对控件绑定，再决定在哪段流程处理。"
    _require("files" in fields)
    return "先按目标缩小候选文件范围，列出关联词，再沿依赖核对需要一起查看的实现。"


def _passed_calls(trace, attempt):
    _require(type(attempt) is int and attempt in (1, 2))
    calls = [row for row in trace["calls"] if row["unit"].startswith(f"proposal-{attempt}-")]
    _require(1 <= len(calls) <= 4 and all(row["unit"] == f"proposal-{attempt}-{i}"
                                         for i, row in enumerate(calls, 1)))
    return calls


def _retained(fields, *, last, choices):
    # When a preliminary category is followed by a full control comparison,
    # only the final decision is evidenced by the delivered result.
    if "operation" in fields and any("entry" in row for row in choices):
        return False
    return "edits" not in fields or last


def _candidates(host, meta, record, pending):
    mandate = _accepted(host, meta, record, pending)
    trace = _authorship(host, meta)
    _require(trace["mandate"] == digest(mandate))
    plan = host.plan(meta["proposal"]["units"][0]["run"]["input"]["plan_ref"])
    entry = host.resolve(plan["proposal"])
    _require(trace["trial"] == plan["trial"] and trace["decision"] == plan["decision"]
             and digest(["proposal", entry]) == plan["proposal"] and entry["mandate"] == trace["mandate"])
    manager = host.changes
    if getattr(manager,"commissioned",False):
        from .engineering_memory import candidates
        def current():
            _require(_accepted(host,meta,record,pending)==mandate)
        return candidates(manager,mandate,entry,trace,record,write=pending,check=current)
    result = {}
    accepted = _passed_calls(trace, entry["round"])
    requests = [json.loads(host.resolve(row["context"])["text"]) for row in accepted]
    fields = [request["schema"]["properties"] for request in requests]
    for row,request in zip(accepted,requests):
        key = key_for(manager, mandate["goal"], row["unit"])
        iid = key["invocation_id"]
        role = responsible(request)
        if not _retained(request["schema"]["properties"],last=row==accepted[-1],choices=fields):
            # A technically invalid edit returned to the author is evidence of
            # effort, not evidence that the rejected method succeeded.
            continue
        mid = mandate["team"][role]["holder"]
        fact = manager.registry.get_fact(row["fact"])
        source = f'stage-e://{mandate["goal"]}/runtime/receipts/{iid}'
        evidence = [dict(kind="task_receipt", ref=source, sha256=row["sha256"])]
        _require(fact["member_id"] == mid and fact["project_id"] == key["project_id"]
                 and fact["event_type"] == "receipt" and fact["source_ref"] == source
                 and fact["goal_ref"] == mandate["goal"] and fact["unit_ref"] == row["unit"]
                 and fact["runtime_id"] == iid and fact["model_id"] == manager.model
                 and fact["outcome"] == "succeeded" and not fact["late"] and fact["evidence"] == evidence)
        result[iid] = dict(member_id=mid, project_id=key["project_id"], evidence=evidence,
            applies_to=["local.code.proposal", "proposal." + role], model_scope=manager.model,
            method=_method(request["schema"]["properties"], entry["result"]),
            conditions="限同一项目、模型与职责。候选方法仍须单独确认，新任务须另获授权。",
            counterexamples="入口、材料或验收条件改变时须重新核对。退回的提案不能当作成功依据。",
            outcome="useful")
    return result


def _matches(row, expected):
    return (row["status"] in ("candidate", "confirmed") and row["correction_of"] is None
            and all(row[k] == v for k, v in expected.items()))


def retain(host, meta, record, save):
    expected = _candidates(host, meta, record, True)
    saved = record.get("authorExperience", {})
    _require(type(saved) is dict and saved.keys() <= expected.keys())
    db = host.changes.registry
    for iid, spec in expected.items():
        _accepted(host, meta, record, True)
        if iid in saved:
            _require(_matches(db.get_experience(saved[iid]), spec))
            continue
        row = db.propose_experience(**spec, once_per_receipt=True)
        _require(_matches(row, spec))
        saved[iid] = row["experience_id"]
        record["authorExperience"] = saved
        save()
    _accepted(host, meta, record, True)


@read_only_records()
def methods(host, meta, record, *, delivery=None):
    try:
        saved = record.get("authorExperience")
        if not saved or record.get("pending") is not False:
            return []
        expected = _candidates(host, meta, record, False)
        _require(saved.keys() == expected.keys())
        result = [spec["method"] for iid, spec in expected.items()
                  if _matches(host.changes.registry.get_experience(saved[iid]), spec)]
        _accepted(host, meta, record, False)
        if delivery is not None:
            from .reuse_grant import describe
            describe(host.changes, meta["goalId"], expected, delivery)
        return result
    except (Refusal, OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError,
            IndexError, ImportError, sqlite3.Error):
        return []
