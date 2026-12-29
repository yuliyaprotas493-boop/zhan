"""Stage E Closure · Track 3 统一授权与调用回执：同一 invocationId 贯穿调用前授权、E 记录与 D genai_spans。

- new_invocation_id：由 (eGoalId, kind, seq, attempt) 确定性派生，调用前生成。
- authorize_invocation：真正外呼 / 写文件 / 跑沙箱 / 提交候选之前，按 D 权威状态与调用上限预授权；
  暂停、撤销、超上限或权威不可读时拒绝，并把拒绝写入 E 审计 d-authority-audit.jsonl 与 D genai_spans
  （outcome='rejected'，未发生真实调用）。
- record_unified_receipt：以 span_id = invocationId 写入 D 既有 genai_spans 表（不改表结构）；
  费用未知时 actual/estimated 均为 SQL NULL、cost_source='unpriced'，绝不写 0；同时在 E 目标目录
  unified-receipts.jsonl 记录同一 invocationId。
- verify_receipt_consistency：核对 E 每次模型调用的 invocationId 在 D genai_spans 中存在、dGoalId 一致、
  费用语义未被伪造。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from . import d_authority as da
from . import ledger

AUDIT = "d-authority-audit.jsonl"
RECEIPTS = "unified-receipts.jsonl"
ACTIONS = ("model_call", "file_write", "sandbox_run", "candidate_commit")


def new_invocation_id(e_goal_id: str, kind: str, seq: int, attempt: int = 1) -> str:
    raw = f"{e_goal_id}|{kind}|{int(seq)}|{int(attempt)}"
    return "inv-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:28]


def _spans_db(path: str | Path | None) -> Path:
    return Path(path) if path else ledger.db_path()


def _open_spans(path: Path) -> sqlite3.Connection:
    orca = Path(__file__).resolve().parents[1] / "orca"
    if str(orca) not in sys.path:
        sys.path.insert(0, str(orca))
    import genai_span_db
    return genai_span_db.open_db(path)


def cap_status(route: dict | None, call_cap: int | None = None, calls_used: int | None = None) -> dict:
    """只读检查调用上限，不占用额度（占用仍由既有 ledger.reserve_call 在外呼时原子完成）。"""
    route = route or {}
    cap = call_cap if call_cap is not None else route.get("callCap")
    used = calls_used
    if used is None and route.get("callLedger"):
        try:
            used = int(json.loads(Path(route["callLedger"]).read_text("utf-8"))["used"])
        except (OSError, ValueError, KeyError, TypeError):
            used = 0
    used = int(used or 0)
    if cap and used >= int(cap):
        return {"ok": False, "cap": int(cap), "used": used}
    return {"ok": True, "cap": int(cap) if cap else None, "used": used}


def _write_span(db: Path, invocation_id: str, *, e_goal_id: str, meta: dict, outcome: str, route: dict | None,
                usage: dict | None, latency_ms: int, error_code: str, cost_usd: float | None) -> dict:
    orca = Path(__file__).resolve().parents[1] / "orca"
    if str(orca) not in sys.path:
        sys.path.insert(0, str(orca))
    import genai_spans
    route, usage = route or {}, usage or {}
    known = usage.get("prompt_tokens") is not None
    conn = _open_spans(db)
    try:
        sid, inserted = genai_spans.record_span(
            conn, seat="stage-e", task_id=e_goal_id or "", operation="chat." + str(meta.get("kind") or "env_step"),
            provider=str(route.get("id") or ""), model=str(route.get("model") or ""),
            input_tokens=int(usage.get("prompt_tokens") or 0), output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=int(latency_ms or 0), outcome=outcome, error_code=error_code[:200],
            span_id=invocation_id, trace_id=invocation_id, cost_source="unpriced", price_map={},
            actual_cost_usd=cost_usd, estimated_cost_usd=None,
            meta={**meta, "usageKnown": known, "costKnown": cost_usd is not None})
    finally:
        conn.close()
    return {"spanId": sid, "inserted": inserted, "db": str(db)}


def authorize_invocation(e_goal_dir: str | Path, invocation_id: str, *, d_goal_id: str | None,
                         config_path: str | None, e_goal_id: str = "", action: str = "model_call",
                         route: dict | None = None, call_cap: int | None = None, calls_used: int | None = None,
                         d_db_path: str | Path | None = None, kind: str = "env_step") -> dict:
    """返回 {"allowed", "invocationId", "control", "reason", "authority"}；拒绝时写审计。未绑定 D 目标时只查上限。"""
    if action not in ACTIONS:
        raise ValueError("unknown action: " + str(action))
    gdir = Path(e_goal_dir)
    if d_goal_id and config_path:
        auth = da.read_d_goal_authority(d_goal_id, config_path, e_goal_dir=gdir)
    else:
        auth = {"control": "unbound", "allowed": True, "reason": None, "planRevision": None, "dGoalId": None}
    allowed, reason = bool(auth["allowed"]), auth.get("reason")
    cap = cap_status(route, call_cap, calls_used)
    if allowed and action == "model_call" and not cap["ok"]:
        allowed, reason = False, "model_call_cap_reached:%d" % cap["cap"]
    decision = {"allowed": allowed, "invocationId": invocation_id, "action": action, "control": auth["control"],
                "reason": reason, "planRevision": auth.get("planRevision"), "revised": auth.get("revised", False),
                "revisedInstruction": auth.get("revisedInstruction") if auth.get("revised") else None,
                "cap": cap, "authority": auth}
    row = {"invocationId": invocation_id, "eGoalId": e_goal_id, "dGoalId": d_goal_id, "action": action,
           "decision": "allowed" if allowed else "denied", "control": auth["control"], "reason": reason,
           "planRevision": auth.get("planRevision"), "kind": kind}
    import time
    row["at"] = int(time.time())
    da.append_jsonl(gdir / AUDIT, row)
    if not allowed and d_goal_id:
        try:
            decision["denialSpan"] = _write_span(
                _spans_db(d_db_path), invocation_id + "-denied", e_goal_id=e_goal_id, route=route, usage=None,
                latency_ms=0, outcome="rejected", error_code=str(reason or auth["control"]), cost_usd=None,
                meta={"stage": "E", "kind": kind, "unifiedReceipt": True, "authorization": "denied",
                      "invocationId": invocation_id, "dGoalId": d_goal_id, "eGoalId": e_goal_id,
                      "planRevision": auth.get("planRevision"), "control": auth["control"], "action": action,
                      "modelCallMade": False})
        except Exception as e:  # noqa: BLE001
            decision["denialSpan"] = {"ledgerError": type(e).__name__ + ": " + str(e)[:200]}
    return decision


def authorize_commit(e_goal_dir, invocation_id: str, **kw) -> dict:
    """候选提交门前置：暂停、撤销、权威不可读均阻止提交。"""
    return authorize_invocation(e_goal_dir, invocation_id, action="candidate_commit", **kw)


def record_unified_receipt(e_goal_dir: str | Path, invocation_id: str, *, d_goal_id: str | None, e_goal_id: str,
                           plan_revision: int | None, route: dict | None = None, res: dict | None = None,
                           latency_ms: int = 0, outcome: str = "ok", error_code: str = "", kind: str = "env_step",
                           cost_usd: float | None = None, d_db_path: str | Path | None = None) -> dict:
    usage = (res or {}).get("usage") or {}
    if cost_usd is not None and (not isinstance(cost_usd, (int, float)) or cost_usd < 0):
        raise ValueError("cost_usd must be a non-negative number or None (unknown)")
    route2 = dict(route or {})
    if (res or {}).get("responseModel"):
        route2["model"] = res["responseModel"]
    meta = {"stage": "E", "kind": kind, "unifiedReceipt": True, "authorization": "allowed",
            "invocationId": invocation_id, "dGoalId": d_goal_id, "eGoalId": e_goal_id,
            "planRevision": plan_revision, "route": route2.get("id"), "funding": route2.get("funding"),
            "totalTokens": usage.get("total_tokens"), "modelCallMade": True,
            "costNote": "费用未知，不按 0 计" if cost_usd is None else "调用方提供的已知费用"}
    out = {"invocationId": invocation_id}
    try:
        out.update(_write_span(_spans_db(d_db_path), invocation_id, e_goal_id=e_goal_id, meta=meta, outcome=outcome,
                               route=route2, usage=usage, latency_ms=latency_ms, error_code=error_code,
                               cost_usd=cost_usd))
    except Exception as e:  # noqa: BLE001
        out["ledgerError"] = type(e).__name__ + ": " + str(e)[:200]
    import time
    da.append_jsonl(Path(e_goal_dir) / RECEIPTS, {
        "invocationId": invocation_id, "eGoalId": e_goal_id, "dGoalId": d_goal_id, "planRevision": plan_revision,
        "kind": kind, "outcome": outcome, "promptTokens": usage.get("prompt_tokens"),
        "completionTokens": usage.get("completion_tokens"), "costUsd": cost_usd,
        "costKnown": cost_usd is not None, "spanId": out.get("spanId"), "ledgerError": out.get("ledgerError"),
        "at": int(time.time())})
    return out


def _e_model_calls(gdir: Path) -> list[dict]:
    calls = [r for r in da.read_jsonl(gdir / RECEIPTS)]
    meta = da._read_json(gdir / "meta.json", {})
    seen = {c.get("invocationId") for c in calls}
    for c in (meta.get("modelCalls") or []) if isinstance(meta, dict) else []:
        if isinstance(c, dict) and c.get("invocationId") and c["invocationId"] not in seen:
            calls.append({"invocationId": c["invocationId"], "dGoalId": c.get("dGoalId"), "source": "meta.modelCalls"})
    return calls


def verify_receipt_consistency(d_db_path: str | Path, e_goal_dir: str | Path) -> dict:
    gdir = Path(e_goal_dir)
    calls = _e_model_calls(gdir)
    problems: list[dict] = []
    db = Path(d_db_path)
    if not db.is_file():
        return {"ok": False, "checked": 0, "problems": [{"error": "d_spans_db_missing", "db": str(db)}]}
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        checked = 0
        for c in calls:
            iid = c.get("invocationId")
            if not iid or c.get("_corrupt"):
                problems.append({"error": "e_record_without_invocation_id", "record": c})
                continue
            checked += 1
            row = conn.execute("SELECT actual_cost_usd, estimated_cost_usd, cost_source, outcome, meta_json"
                               " FROM spans WHERE span_id=?", (iid,)).fetchone()
            if row is None:
                problems.append({"invocationId": iid, "error": "missing_in_d_genai_spans"})
                continue
            actual, estimated, source, outcome, meta_json = row
            meta = json.loads(meta_json or "{}")
            if c.get("dGoalId") is not None and meta.get("dGoalId") != c.get("dGoalId"):
                problems.append({"invocationId": iid, "error": "d_goal_id_mismatch",
                                 "e": c.get("dGoalId"), "d": meta.get("dGoalId")})
            if meta.get("invocationId") != iid:
                problems.append({"invocationId": iid, "error": "span_meta_invocation_id_mismatch"})
            if not c.get("costKnown", False):
                if actual is not None or estimated is not None or source != "unpriced":
                    problems.append({"invocationId": iid, "error": "unknown_cost_fabricated",
                                     "actual": actual, "estimated": estimated, "costSource": source})
            if outcome == "rejected" and meta.get("authorization") == "denied":
                problems.append({"invocationId": iid, "error": "denied_authorization_recorded_as_call"})
    finally:
        conn.close()
    return {"ok": not problems, "checked": checked, "problems": problems}
