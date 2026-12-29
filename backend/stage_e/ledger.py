"""Stage E · D/E 共用账本：把 Stage E 的真实模型调用与目标状态写入 D 阶段既有 SQLite 账本。

- 调用回执：复用 D 阶段 OTel GenAI span 账本（backend/orca/genai_spans.py 的 record_span，默认
  backend/orca/genai-spans.sqlite3，可用 GENAI_SPANS_DB 改指测试库）。费用未知时 actual/estimated 均为
  NULL、cost_source='unpriced'，绝不写 0；token 用量缺失时在 meta 里标 usageKnown=false。
- 目标状态：同一 SQLite 文件内的附加表 stage_e_goals（只增表，不改 D 阶段 spans 表结构与语义）。
- 调用上限：线路配置 callCap/callLedger 时，真实外呼前先在 callLedger 里原子计数，超过上限直接拒绝，
  用于保护用户授权的测试额度。
- 账本写入失败不影响工作台执行，但会如实记录 ledgerError，不静默吞掉。
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from pathlib import Path

ORCA = Path(__file__).resolve().parents[1] / "orca"


class CallCapExceeded(Exception):
    pass


def db_path() -> Path:
    env = os.environ.get("GENAI_SPANS_DB", "").strip()
    if env:
        return Path(env)
    data = os.environ.get("CONSOLE_DATA_DIR", "").strip()
    if data:  # 与 D 阶段同一数据根（测试用临时 CONSOLE_DATA_DIR 时自然隔离，不污染仓库账本）
        return Path(data) / "genai-spans.sqlite3"
    if str(ORCA) not in sys.path:
        sys.path.insert(0, str(ORCA))
    import genai_spans
    return Path(genai_spans.DEFAULT_DB_PATH)


def reserve_call(route: dict) -> int | None:
    """真实外呼前占用一次调用额度；返回占用后的累计次数。未配置上限则不计数。"""
    cap, ledger = route.get("callCap"), route.get("callLedger")
    if not cap or not ledger:
        return None
    path = Path(ledger)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        raw = f.read().strip()
        used = int(json.loads(raw)["used"]) if raw else 0
        if used >= int(cap):
            raise CallCapExceeded("model_call_cap_reached:%d" % int(cap))
        used += 1
        f.seek(0)
        f.truncate()
        f.write(json.dumps({"used": used, "cap": int(cap)}))
        return used


def _open():
    if str(ORCA) not in sys.path:
        sys.path.insert(0, str(ORCA))
    import genai_span_db
    conn = genai_span_db.open_db(db_path())
    conn.execute("""CREATE TABLE IF NOT EXISTS stage_e_goals(
        goal_id TEXT PRIMARY KEY, goal_text TEXT NOT NULL, status TEXT NOT NULL, shape TEXT,
        planning_origin TEXT, planning_model TEXT, funding TEXT, declaration_origin TEXT,
        model_calls INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER,
        cost_micros INTEGER, cost_known INTEGER NOT NULL, deliverable_path TEXT, deliverable_sha256 TEXT,
        unit_count INTEGER, artifact_count INTEGER, updated_at INTEGER NOT NULL)""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(stage_e_goals)").fetchall()}
    for col, typ in (("deliverable_path", "TEXT"), ("deliverable_sha256", "TEXT"),
                     ("unit_count", "INTEGER"), ("artifact_count", "INTEGER")):
        if col not in cols:
            conn.execute(f"ALTER TABLE stage_e_goals ADD COLUMN {col} {typ}")
    return conn


def record_model_call(route: dict, kind: str, goal_id: str, res: dict | None, latency_ms: int,
                      outcome: str, error_code: str = "", attempt: int = 1) -> dict:
    usage = (res or {}).get("usage") or {}
    known_usage = bool(usage) and usage.get("prompt_tokens") is not None
    free = route.get("funding") == "free"
    meta = {"stage": "E", "kind": kind, "route": route.get("id"), "funding": route.get("funding"),
            "attempt": attempt, "usageKnown": known_usage,
            "totalTokens": usage.get("total_tokens") if known_usage else None,
            "costKnown": free, "costNote": "线路声明 free" if free else "费用未知，不按 0 计",
            "protocolTestHarness": bool(route.get("protocolTestHarness"))}
    try:
        if str(ORCA) not in sys.path:
            sys.path.insert(0, str(ORCA))
        import genai_spans
        conn = _open()
        try:
            sid, _ = genai_spans.record_span(
                conn, seat="stage-e", task_id=goal_id or "", operation="chat." + kind,
                provider=str(route.get("id") or ""), model=str((res or {}).get("responseModel") or route.get("model") or ""),
                input_tokens=int(usage.get("prompt_tokens") or 0) if known_usage else 0,
                output_tokens=int(usage.get("completion_tokens") or 0) if known_usage else 0,
                latency_ms=int(latency_ms), outcome=outcome, error_code=error_code[:200],
                cost_source="unpriced", price_map={}, meta=meta)
        finally:
            conn.close()
        return {"spanId": sid, "db": str(db_path())}
    except Exception as e:  # noqa: BLE001
        return {"ledgerError": type(e).__name__ + ": " + str(e)[:200]}


def sync_goal(m: dict, declaration_origin: str | None = None, *, host=None) -> dict:
    prov = m.get("provenance") or {}
    calls = m.get("modelCalls") or []
    prompt = sum(c.get("promptTokens") or 0 for c in calls) if calls and all(c.get("usageKnown") for c in calls) else None
    completion = sum(c.get("completionTokens") or 0 for c in calls) if calls and all(c.get("usageKnown") for c in calls) else None
    from .handoff import cost_facts
    cost = cost_facts(m, host=host)
    deliv_path = m.get("deliverable") or ""
    arts = [a for r in (m.get("receipts") or {}).values() for a in (r.get("artifacts") or [])]
    deliv_sha = next((a.get("sha256") for a in arts if a.get("path") == deliv_path), None)
    unit_cnt = len((m.get("proposal") or {}).get("units") or [])
    try:
        conn = _open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""INSERT INTO stage_e_goals(goal_id, goal_text, status, shape, planning_origin, planning_model,
                funding, declaration_origin, model_calls, prompt_tokens, completion_tokens, cost_micros, cost_known,
                deliverable_path, deliverable_sha256, unit_count, artifact_count, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(goal_id) DO UPDATE SET goal_text=excluded.goal_text, status=excluded.status, shape=excluded.shape,
                planning_origin=excluded.planning_origin, planning_model=excluded.planning_model, funding=excluded.funding,
                declaration_origin=COALESCE(excluded.declaration_origin, stage_e_goals.declaration_origin),
                model_calls=excluded.model_calls, prompt_tokens=excluded.prompt_tokens,
                completion_tokens=excluded.completion_tokens, cost_micros=excluded.cost_micros,
                cost_known=excluded.cost_known, deliverable_path=excluded.deliverable_path,
                deliverable_sha256=excluded.deliverable_sha256, unit_count=excluded.unit_count,
                artifact_count=excluded.artifact_count, updated_at=excluded.updated_at""",
                         (m["goalId"], m["text"], m["status"], m.get("shape"), prov.get("origin"), prov.get("model"),
                          prov.get("funding"), declaration_origin, len(calls), prompt, completion,
                          cost["spentMicros"] if cost["known"] else None, 1 if cost["known"] else 0,
                          deliv_path, deliv_sha, unit_cnt, len(arts), int(time.time())))
            conn.execute("COMMIT")
        finally:
            conn.close()
        return {"ok": True, "db": str(db_path())}
    except Exception as e:  # noqa: BLE001
        return {"ledgerError": type(e).__name__ + ": " + str(e)[:200]}


def read_goal(goal_id: str) -> dict | None:
    conn = _open()
    try:
        cur = conn.execute("SELECT * FROM stage_e_goals WHERE goal_id=?", (goal_id,))
        row = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], row)) if row else None
    finally:
        conn.close()


def calls_for(goal_id: str) -> list[dict]:
    conn = _open()
    try:
        rows = conn.execute("SELECT span_id, operation, model, input_tokens, output_tokens, actual_cost_usd, cost_source,"
                            " latency_ms, outcome, meta_json FROM spans WHERE task_id=? AND seat='stage-e' ORDER BY created_at_utc",
                            (goal_id,)).fetchall()
        return [dict(zip(("spanId", "operation", "model", "inputTokens", "outputTokens", "actualCostUsd", "costSource",
                          "latencyMs", "outcome", "meta"), r[:9] + (json.loads(r[9]),))) for r in rows]
    finally:
        conn.close()



def list_goals(limit: int = 50) -> list[dict]:
    conn = _open()
    try:
        cur = conn.execute("SELECT * FROM stage_e_goals ORDER BY updated_at DESC LIMIT ?", (int(limit),))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()
