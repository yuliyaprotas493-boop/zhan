"""Stage E · 授权范围内的有界失败自修复 + D 权威改口后的待执行单元修订。

- 单元在 bwrap 沙箱失败（非零退出、断言失败、语法错误、缺少声明产物）时，若仍在授权边界内：
  同一工作区、同一能力（不更换 capabilityId、不改 outputs、不触碰外部副作用）、修复次数 < maxRepairs（默认 2）、
  已配置已授权模型线路、且 D 权威闸门允许继续；
  则把真实 exitCode 与截断后的 stdout/stderr 回执交给模型，要求只修正该单元的内容/代码，然后重新在 bwrap 中执行验证。
- 每次尝试都记录：失败回执（exitCode/stderr/stdout）、模型调用与 token、修复后回执；不静默掩盖，不无限循环。
- 失败单元若已写出部分产物，重跑前把它们移入 .failed-attempts/ 留证，避免旧文件被误当新产物。
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

MAX_REPAIRS = 2
REPAIRABLE_CAPS = ("cmd.python3", "cmd.node", "fn.fs.write")

REPAIR_SYSTEM = """你是工程修复者。一个执行单元在 bwrap 沙箱中失败。根据真实回执修正该单元自身的内容或代码，使其通过。
只输出单个 JSON（无 markdown）：
- 若单元是脚本：{"args": ["-c", "修正后的完整代码"]}（保持原解释器参数形式）
- 若单元是写文件：{"content": "修正后的完整文件内容"}
约束：不得改变任务目标、输出路径或能力；不得访问网络；代码在自测失败时必须以非零退出码结束。
如果失败根因在本目标此前产出的其他文件（例如测试脚本检查的实现文件），不要削弱测试来通过；
改为输出 {"files": {"work/<goalId>/文件名": "修正后的完整文件内容"}}，只允许修改下面 workspaceFiles 中列出的本目标产物，宿主写回后会重新在 bwrap 中运行失败单元验证。修正后的文件内容也可用原文文件块给出：值写成 {"$block":"名称"}，JSON 之外另起一行 <<<FILE 名称 ，原样写内容，再单独一行 >>>FILE 。"""

REVISE_SYSTEM = """用户通过权威入口修改了目标或追加了约束。请在新约束下修订这个尚未执行的单元的内容或代码。
只输出单个 JSON（无 markdown）：脚本单元 {"args": [...]}；写文件单元 {"content": "..."}。
不得改变输出路径或能力；若原内容已满足新约束，原样返回。"""


def _route():
    from .model_config import resolve_route
    return resolve_route()


def _ask(route, system, payload, kind, gid):
    from .model_bridge import CALLS, ModelError, call_records, chat, extract_json
    mark = len(CALLS)
    try:
        res = chat(route, [{"role": "system", "content": system},
                           {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                   kind=kind, goal_id=gid, attempt=1)
    except ModelError as e:
        return None, call_records(CALLS[mark:]), str(e)
    from .work_semantics import parse_model_output
    return parse_model_output(res["text"], extract_json)[0], call_records(CALLS[mark:]), None


def _materialized_input(run, files_root):
    from .work_semantics import materialize_run
    return materialize_run(run, files_root).get("input") or {}


MAX_CONTEXT_CHARS = 24000


def workspace_files(m: dict, files_root: Path, run: dict) -> dict:
    """本目标 work/<gid>/ 下已落盘的文本产物（有总量上限），供修复者定位失败根因。"""
    base = files_root / "work" / m["goalId"]
    out, total = {}, 0
    own = set(run.get("outputs") or [])
    if not base.is_dir():
        return out
    for f in sorted(base.rglob("*")):
        rel = str(f.relative_to(files_root))
        if not f.is_file() or ".semantics" in f.parts or rel in own:
            continue
        try:
            text = f.read_text("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if total + len(text) > MAX_CONTEXT_CHARS:
            out[rel] = text[: max(0, MAX_CONTEXT_CHARS - total)] + chr(10) + "…(截断)"
            break
        out[rel] = text
        total += len(text)
    return out


def _produced_by_goal(m: dict) -> set[str]:
    got = set()
    for r in m.get("receipts", {}).values():
        for a in r.get("artifacts", []) or []:
            got.add(a["path"])
    return got


def _apply_files_fix(wb, m: dict, fix: dict, files_root: Path, tag: str) -> tuple[str | None, list[dict]]:
    """修复失败单元所依赖的本目标产物：仅限本目标已产出、位于 work/<gid>/ 下的文件。"""
    import hashlib
    gid = m["goalId"]
    files = fix.get("files")
    if not isinstance(files, dict) or not files:
        return "repair_missing_files", []
    allowed = _produced_by_goal(m)
    changed = []
    for rel, content in files.items():
        if not isinstance(rel, str) or not isinstance(content, str):
            return "repair_files_invalid", []
        if not rel.startswith("work/" + gid + "/") or ".." in rel.split("/") or rel not in allowed:
            return "repair_file_outside_goal_artifacts: " + str(rel)[:120], []
    for rel, content in files.items():
        f = files_root / rel
        before = f.read_text("utf-8") if f.is_file() else ""
        if before == content:
            continue
        bak = files_root / ".failed-attempts" / ("before-" + tag) / rel
        bak.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file():
            bak.write_text(before, encoding="utf-8")
        f.write_text(content, encoding="utf-8")
        changed.append({"path": rel, "beforeSha256": hashlib.sha256(before.encode()).hexdigest(),
                        "afterSha256": hashlib.sha256(content.encode()).hexdigest()})
    if not changed:
        return "repair_files_unchanged", []
    return None, changed


def _apply_fix(unit: dict, fix, gid: str, files_root: Path, tag: str) -> str | None:
    """把模型修正写回单元；长内容仍以 artifact 引用保存。返回错误原因或 None。"""
    from .work_semantics import SPILL_CHARS, _spill_one
    run = unit.get("run") or {}
    inp = run.setdefault("input", {})
    cap = run.get("capabilityId")
    if not isinstance(fix, dict):
        return "repair_output_not_json"
    if cap in ("cmd.python3", "cmd.node"):
        args = fix.get("args")
        if not isinstance(args, list) or not args or not all(isinstance(a, str) for a in args):
            return "repair_missing_args"
        old = _materialized_input(run, files_root).get("args") or []
        if old and args[0] != old[0]:
            return "repair_changed_interpreter_mode"
        inp["args"] = [(_spill_one(files_root, gid, f"{unit['id']}.{tag}.arg{i}", a) if len(a) > SPILL_CHARS else a)
                       for i, a in enumerate(args)]
        return None
    if cap == "fn.fs.write":
        c = fix.get("content")
        if not isinstance(c, str):
            return "repair_missing_content"
        inp["content"] = _spill_one(files_root, gid, f"{unit['id']}.{tag}.content", c) if len(c) > SPILL_CHARS else c
        return None
    return "capability_not_repairable"


def _stash_partial_outputs(files_root: Path, run: dict, uid: str, n: int) -> list[str]:
    moved = []
    for rel in run.get("outputs", []) or []:
        f = files_root / rel
        if f.is_file():
            dst = files_root / ".failed-attempts" / f"{uid}.attempt{n}" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dst))
            moved.append(str(dst.relative_to(files_root)))
    return moved


def _receipt_brief(summ: dict) -> dict:
    return {"status": summ.get("status"), "exitCode": summ.get("exitCode"), "sandbox": summ.get("sandbox"),
            "stdout": (summ.get("stdout") or "")[-1500:], "stderr": (summ.get("stderr") or "")[-1500:],
            "artifacts": [a["path"] for a in summ.get("artifacts", [])], "invocationId": summ.get("invocationId")}


def try_repair(wb, m: dict, uid: str, unit: dict, summ: dict) -> bool:
    """失败后在授权范围内有界修复。返回 True 表示修复后重跑成功（单元已记为 done）。"""
    from . import execution
    from .model_bridge import call_records  # noqa: F401
    from .work_semantics import materialize_run
    gid = m["goalId"]
    run = unit.get("run") or {}
    limit = int(m.get("maxRepairs", MAX_REPAIRS))
    repairs = m.setdefault("repairs", [])
    used = sum(1 for r in repairs if r["unitId"] == uid)
    if run.get("capabilityId") not in REPAIRABLE_CAPS or used >= limit:
        return False
    if (summ.get("stderr") or "").startswith("bwrap: loopback: Failed to create NETLINK_ROUTE socket:"):
        m["log"].append({"unit": uid, "repairSkipped": "sandbox_unavailable"})
        return False
    route, diag = _route()
    if route is None:
        m["log"].append({"unit": uid, "repairSkipped": diag.get("reason")})
        return False
    files_root = wb.gdir(gid) / "files"
    while used < limit:
        if m.get("authority"):
            from .authority import gate
            g = gate(wb, m, "before_repair:" + uid)
            if not g["allowed"]:
                repairs.append({"unitId": uid, "repair": used + 1, "skipped": g["reason"], "at": int(time.time())})
                return False
        used += 1
        failure = _receipt_brief(summ)
        cur = _materialized_input(run, files_root)
        payload = {"goal": m["text"], "workspaceFiles": workspace_files(m, files_root, run),
                   "unit": {"id": uid, "purpose": unit.get("purpose"),
                                               "capabilityId": run.get("capabilityId"), "outputs": run.get("outputs")},
                   "currentInput": cur, "failureReceipt": failure, "repairAttempt": used, "maxRepairs": limit}
        from .authority import revision_context
        if revision_context(m):
            payload["authorityRevisions"] = revision_context(m)
        fix, calls, err = _ask(route, REPAIR_SYSTEM, payload, "repair", gid)
        rec = {"unitId": uid, "repair": used, "at": int(time.time()), "failureReceipt": failure,
               "modelCalls": calls, "modelError": err, "modelOutput": fix if isinstance(fix, dict) else None}
        if not err and isinstance(fix, dict) and isinstance(fix.get("files"), dict):
            problem, changed = _apply_files_fix(wb, m, fix, files_root, f"repair{used}")
            rec["changedFiles"] = changed
        else:
            problem = err or _apply_fix(unit, fix, gid, files_root, f"repair{used}")
        if problem:
            rec["result"] = "repair_rejected: " + problem
            repairs.append(rec)
            wb.event(gid, "unit_repair_rejected", unitId=uid, repair=used, reason=problem)
            continue
        rec["stashedPartialOutputs"] = _stash_partial_outputs(files_root, run, uid, used)
        attempt = m["attempts"].get(uid, 0) + 1
        m["attempts"][uid] = attempt
        inv = f"{gid}.{uid}.a{attempt}"
        wb.apply_receipts(m, [{"unitId": uid, "outcome": "started"}])
        wb.save(m)
        from .request_identity import invoke_bound
        receipt = invoke_bound(wb, m, uid, inv, run)
        summ = execution.summarize(receipt)
        summ.update({"unitId": uid, "attempt": attempt, "repair": used})
        m["receipts"][uid] = summ
        rec["rerunReceipt"] = _receipt_brief(summ)
        ok = receipt.get("status") == "succeeded" and len(summ["artifacts"]) == len(run.get("outputs", []))
        rec["result"] = "passed" if ok else "failed_again"
        repairs.append(rec)
        wb.event(gid, "unit_repair_attempt", unitId=uid, repair=used, result=rec["result"],
                 exitCode=summ.get("exitCode"))
        if receipt.get("status") == "unknown":
            wb.apply_receipts(m, [{"unitId": uid, "outcome": "unknown"}])
            return False
        if not ok:
            wb.apply_receipts(m, [{"unitId": uid, "outcome": "failed"}])
        if ok:
            wb.apply_receipts(m, [{"unitId": uid, "outcome": "done",
                                   "artifactRefs": [a["path"] for a in summ["artifacts"]], "actualCostMicros": 0}])
            return True
    return False


def apply_authority_revision(wb, m: dict, uid: str, unit: dict) -> None:
    """D 权威改口后，尚未执行的模型生成单元在修订约束下重新生成内容（每个修订版本每个单元最多一次）。"""
    from .authority import revision_context
    revs = revision_context(m)
    if not revs:
        return
    run = unit.get("run") or {}
    if run.get("capabilityId") not in REPAIRABLE_CAPS:
        return
    if (m.get("provenance") or {}).get("origin") not in ("model", "protocol_test_harness"):
        return
    done = m.setdefault("revisionApplied", {})
    latest = revs[-1]["planRevision"]
    if done.get(uid, 0) >= latest:
        return
    done[uid] = latest
    route, diag = _route()
    entry = {"unitId": uid, "planRevision": latest, "digest": revs[-1]["digest"], "at": int(time.time())}
    if route is None:
        entry["result"] = "no_model_route: " + str(diag.get("reason"))
    else:
        gid = m["goalId"]
        files_root = wb.gdir(gid) / "files"
        payload = {"originalGoal": m["text"], "authorityRevisions": revs,
                   "unit": {"id": uid, "purpose": unit.get("purpose"), "capabilityId": run.get("capabilityId"),
                            "outputs": run.get("outputs")},
                   "currentInput": _materialized_input(run, files_root)}
        fix, calls, err = _ask(route, REVISE_SYSTEM, payload, "revise", gid)
        problem = err or _apply_fix(unit, fix, gid, files_root, f"rev{latest}")
        entry.update({"modelCalls": calls, "result": "revised" if not problem else "revision_rejected: " + problem})
    m.setdefault("authorityRevisionApplications", []).append(entry)
    for r in (m.get("authority") or {}).get("revisions", []):
        if r["planRevision"] == latest:
            r.setdefault("appliedToPendingUnits", []).append({"unit": uid, "result": entry["result"]})
    wb.event(m["goalId"], "authority_revision_applied", **{k: entry[k] for k in ("unitId", "planRevision", "result")})
