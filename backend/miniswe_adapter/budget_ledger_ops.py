"""Schema migration, pool/member quota math, lifecycle aggregation, and optional Rust verification."""
from __future__ import annotations

import math
import sqlite3
import time
from pathlib import Path

LIFECYCLE_PHASES = ("plan", "attempt", "failure", "retry", "review", "rework", "wait")
ACTIVE_LEASE_FILTER = "status NOT IN ('cancelled','reconciled_unused')"

LEASE_EXTRA_COLUMNS = (
    ("invocation", "TEXT"), ("request_hash", "TEXT"), ("receipt", "TEXT"),
    ("prompt", "INTEGER"), ("completion", "INTEGER"), ("cost", "REAL"),
    ("pending", "INTEGER DEFAULT 0"), ("conflict", "TEXT"),
    ("dispatch_state", "TEXT DEFAULT 'reserved_unsent'"), ("payload_hash", "TEXT"),
    ("pool", "TEXT DEFAULT 'execution'"), ("member_id", "TEXT"),
    ("goal_id", "TEXT"), ("phase", "TEXT DEFAULT 'attempt'"),
    ("max_cost_usd", "REAL"), ("cost_unit", "TEXT"),
    ("wait_ms", "INTEGER DEFAULT 0"), ("updated_at", "REAL"), ("reconciled_by", "TEXT"),
)


def valid_cost(v) -> bool:
    return type(v) in (int, float) and math.isfinite(v) and 0.0 <= float(v) <= 1e308


def migrate_schema(c: sqlite3.Connection, seed_spent: int, seed_cost: float, seed_unknown_cost: int) -> None:
    c.execute(
        "CREATE TABLE IF NOT EXISTS totals (id INTEGER PRIMARY KEY CHECK (id=1), spent INTEGER NOT NULL,"
        " prompt INTEGER NOT NULL, completion INTEGER NOT NULL, unknown_usage INTEGER NOT NULL,"
        " settled INTEGER NOT NULL, charged_leases INTEGER NOT NULL)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS leases (lease_id TEXT PRIMARY KEY, reserved INTEGER NOT NULL,"
        " status TEXT NOT NULL, charged INTEGER, pid INTEGER, created REAL)"
    )
    fields = {r["name"] for r in c.execute("PRAGMA table_info(leases)")}
    for name, kind in LEASE_EXTRA_COLUMNS:
        if name not in fields:
            c.execute(f"ALTER TABLE leases ADD COLUMN {name} {kind}")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS invocation_idx ON leases(invocation)")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS receipt_idx ON leases(receipt)")
    c.execute("CREATE INDEX IF NOT EXISTS leases_pool_idx ON leases(pool)")
    c.execute("CREATE INDEX IF NOT EXISTS leases_member_idx ON leases(member_id)")
    c.execute("CREATE INDEX IF NOT EXISTS leases_goal_idx ON leases(goal_id)")
    c.execute("INSERT OR IGNORE INTO totals VALUES (1, ?, 0, 0, 0, 0, 0)", (seed_spent,))
    c.execute("CREATE TABLE IF NOT EXISTS limits (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS float_limits (name TEXT PRIMARY KEY, value REAL NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS legacy_cost (id INTEGER PRIMARY KEY, known REAL, missing INTEGER)")
    c.execute("INSERT OR IGNORE INTO legacy_cost VALUES (1, ?, ?)", (seed_cost, seed_unknown_cost))
    c.execute(
        "CREATE TABLE IF NOT EXISTS pools (name TEXT PRIMARY KEY, reserved_floor INTEGER NOT NULL DEFAULT 0,"
        " max_tokens INTEGER, max_steps INTEGER, max_cost_usd REAL, protected INTEGER NOT NULL DEFAULT 0)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS member_leases (member_id TEXT PRIMARY KEY, lease_key TEXT,"
        " pool TEXT NOT NULL DEFAULT 'execution', max_tokens INTEGER NOT NULL, max_steps INTEGER,"
        " max_cost_usd REAL, active INTEGER NOT NULL DEFAULT 1, created REAL)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS lifecycle_events (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " goal_id TEXT NOT NULL, phase TEXT NOT NULL, tokens INTEGER NOT NULL DEFAULT 0,"
        " cost_usd REAL, wait_ms INTEGER NOT NULL DEFAULT 0, invocation TEXT, note TEXT, created REAL)"
    )
    c.execute("CREATE INDEX IF NOT EXISTS lifecycle_goal_idx ON lifecycle_events(goal_id)")


def pool_usage_map(c: sqlite3.Connection) -> dict[str, dict]:
    usage: dict[str, dict] = {}
    for row in c.execute(
        f"SELECT coalesce(pool, 'execution') AS p,"
        f" coalesce(sum(CASE WHEN status='active' THEN reserved ELSE 0 END), 0) AS active_tokens,"
        f" coalesce(sum(CASE WHEN status NOT IN ('active','cancelled','reconciled_unused')"
        f" THEN coalesce(charged, reserved) ELSE 0 END), 0) AS spent_tokens,"
        f" count(*) FILTER (WHERE {ACTIVE_LEASE_FILTER}) AS calls,"
        f" sum(CASE WHEN {ACTIVE_LEASE_FILTER} THEN cost ELSE NULL END) AS known_cost"
        """ FROM (SELECT coalesce(r.pool_id,l.pool) pool,l.status,
            coalesce(r.amount,l.reserved) reserved,coalesce(r.actual,r.amount,l.charged) charged,l.cost
            FROM leases l LEFT JOIN resource_lines r ON l.lease_id=r.lease_id AND r.unit='tokens')
            GROUP BY coalesce(pool, 'execution')"""
    ):
        usage[row["p"]] = {
            "activeTokens": int(row["active_tokens"]), "spentTokens": int(row["spent_tokens"]),
            "calls": int(row["calls"]), "knownCostUsd": row["known_cost"],
        }
    return usage


def check_pool_quota(c: sqlite3.Connection, pool: str, need: int, global_cap: int,
                     spent: int, active_reserved: int, amounts=None) -> tuple[bool, dict]:
    total = sum(amounts.values()) if amounts else need
    pools = {r["name"]: dict(r) for r in c.execute("SELECT * FROM pools")}
    if not pools:
        if spent + active_reserved + total > global_cap:
            return False, {"reason": "pre_call_token_reservation_exceeds_budget", "usedTokens": spent,
                           "alreadyReserved": active_reserved, "reservedTokens": need, "maxTotalTokens": global_cap}
        return True, {}
    usage = pool_usage_map(c)
    protected_reserve = 0
    for name, cfg in pools.items():
        if name == pool or not cfg.get("protected"):
            continue
        floor = int(cfg.get("reserved_floor") or 0)
        u = usage.get(name, {})
        used = int(u.get("spentTokens", 0)) + int(u.get("activeTokens", 0))
        used += (amounts or {}).get(name, 0)
        if floor > used:
            protected_reserve += floor - used
    global_avail = global_cap - spent - active_reserved - protected_reserve
    if total > global_avail:
        return False, {
            "reason": "pool_protected_budget_exhausted" if protected_reserve > 0 else "pre_call_token_reservation_exceeds_budget",
            "pool": pool, "usedTokens": spent, "alreadyReserved": active_reserved,
            "protectedReserveTokens": protected_reserve, "availableTokens": max(0, global_avail),
            "reservedTokens": need, "maxTotalTokens": global_cap,
        }
    cfg = pools.get(pool)
    if cfg:
        u = usage.get(pool, {})
        pool_used = int(u.get("spentTokens", 0)) + int(u.get("activeTokens", 0))
        if cfg.get("max_tokens") is not None and pool_used + need > int(cfg["max_tokens"]):
            return False, {"reason": "pool_token_budget_exhausted", "pool": pool,
                           "poolUsedTokens": pool_used, "poolMaxTokens": int(cfg["max_tokens"]), "reservedTokens": need}
        if cfg.get("max_steps") is not None and int(u.get("calls", 0)) >= int(cfg["max_steps"]):
            return False, {"reason": "pool_step_budget_exhausted", "pool": pool,
                           "poolCalls": int(u.get("calls", 0)), "poolMaxSteps": int(cfg["max_steps"])}
    return True, {}


def check_member_lease(c: sqlite3.Connection, member_id: str, pool: str, need: int,
                       max_cost_usd: float | None) -> tuple[bool, dict]:
    row = c.execute("SELECT * FROM member_leases WHERE member_id=?", (member_id,)).fetchone()
    if not row or not row["active"]:
        return False, {"reason": "member_lease_not_active", "memberId": member_id}
    if row["pool"] and row["pool"] != pool:
        return False, {"reason": "member_lease_pool_mismatch", "memberId": member_id,
                       "leasePool": row["pool"], "requestedPool": pool}
    agg = c.execute(
        f"SELECT coalesce(sum(CASE WHEN status='active' THEN reserved"
        f" WHEN {ACTIVE_LEASE_FILTER} THEN coalesce(charged, reserved) ELSE 0 END), 0) AS used,"
        f" count(*) FILTER (WHERE {ACTIVE_LEASE_FILTER}) AS calls,"
        f" coalesce(sum(CASE WHEN status='active' THEN coalesce(max_cost_usd, 0.0)"
        f" WHEN {ACTIVE_LEASE_FILTER} THEN coalesce(cost, max_cost_usd, 0.0) ELSE 0.0 END), 0.0) AS cost_used"
        f" FROM leases WHERE member_id=?",
        (member_id,),
    ).fetchone()
    used = int(agg["used"])
    if used + need > int(row["max_tokens"]):
        return False, {"reason": "member_lease_token_exhausted", "memberId": member_id,
                       "memberUsedTokens": used, "memberMaxTokens": int(row["max_tokens"]), "reservedTokens": need}
    if row["max_steps"] is not None and int(agg["calls"]) >= int(row["max_steps"]):
        return False, {"reason": "member_lease_step_exhausted", "memberId": member_id,
                       "memberCalls": int(agg["calls"]), "memberMaxSteps": int(row["max_steps"])}
    if row["max_cost_usd"] is not None:
        if max_cost_usd is None:
            return False, {"reason": "cost_upper_bound_unavailable", "memberId": member_id}
        if float(agg["cost_used"]) + float(max_cost_usd) > float(row["max_cost_usd"]) + 1e-12:
            return False, {"reason": "member_lease_cost_exhausted", "memberId": member_id,
                           "memberCostUsed": float(agg["cost_used"]), "memberMaxCostUsd": float(row["max_cost_usd"])}
    return True, {}


def pools_snapshot(c: sqlite3.Connection, global_cap: int | None, spent: int, active: int) -> dict[str, dict]:
    usage = pool_usage_map(c)
    out: dict[str, dict] = {}
    for r in c.execute("SELECT * FROM pools"):
        name = r["name"]
        u = usage.get(name, {"activeTokens": 0, "spentTokens": 0, "calls": 0, "knownCostUsd": None})
        used = u["spentTokens"] + u["activeTokens"]
        rem = (max(0, int(r["max_tokens"]) - used) if r["max_tokens"] is not None
               else (max(0, global_cap - spent - active) if global_cap is not None else None))
        out[name] = {
            "reservedFloor": int(r["reserved_floor"]), "maxTokens": r["max_tokens"],
            "maxSteps": r["max_steps"], "protected": bool(r["protected"]),
            "spentTokens": u["spentTokens"], "activeTokens": u["activeTokens"],
            "remainingTokens": rem, "calls": u["calls"], "knownCostUsd": u["knownCostUsd"],
        }
    return out


def member_leases_snapshot(c: sqlite3.Connection) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in c.execute("SELECT * FROM member_leases"):
        agg = c.execute(
            f"SELECT coalesce(sum(CASE WHEN status='active' THEN reserved ELSE 0 END), 0) AS active_t,"
            f" coalesce(sum(CASE WHEN status NOT IN ('active','cancelled','reconciled_unused')"
            f" THEN coalesce(charged, reserved) ELSE 0 END), 0) AS spent_t,"
            f" count(*) FILTER (WHERE {ACTIVE_LEASE_FILTER}) AS calls FROM leases WHERE member_id=?",
            (r["member_id"],),
        ).fetchone()
        used = int(agg["active_t"]) + int(agg["spent_t"])
        out[r["member_id"]] = {
            "pool": r["pool"], "active": bool(r["active"]), "maxTokens": int(r["max_tokens"]),
            "maxSteps": r["max_steps"], "maxCostUsd": r["max_cost_usd"],
            "spentTokens": int(agg["spent_t"]), "activeTokens": int(agg["active_t"]),
            "remainingTokens": max(0, int(r["max_tokens"]) - used), "calls": int(agg["calls"]),
        }
    return out


def settle_in_tx(c: sqlite3.Connection, lease_id: str, counts, receipt_id, cost,
                 payload_hash: str | None, phase: str | None, wait_ms: int | None) -> dict:
    row = c.execute("SELECT * FROM leases WHERE lease_id=? OR invocation=?", (lease_id, lease_id)).fetchone()
    if not row or row["conflict"] or row["status"] in ("cancelled", "reconciled_unused") or (
        not row["invocation"] and row["status"] != "active"
    ):
        reason = "lease_cancelled" if (row and row["status"] in ("cancelled", "reconciled_unused")) else "lease_not_active"
        return {"settled": False, "reason": reason}
    lid, active = row["lease_id"], row["status"] == "active"
    receipt_id = receipt_id or row["invocation"] or lid
    conflict = False
    same_payload = (payload_hash is None or row["payload_hash"] is None or row["payload_hash"] == payload_hash)
    if row["receipt"] and counts and row["receipt"] == receipt_id and row["cost"] is None and cost is not None:
        if counts == (row["charged"], row["prompt"], row["completion"]) and same_payload:
            c.execute("UPDATE leases SET cost=?, updated_at=? WHERE lease_id=?", (cost, time.time(), lid))
            return {"settled": True, "charged": row["charged"], "receiptId": receipt_id,
                    "invocation": row["invocation"], "pending": False, "costUsd": cost}
    if row["receipt"]:
        if not counts or (row["receipt"] == receipt_id
                          and counts == (row["charged"], row["prompt"], row["completion"])
                          and same_payload and (cost is None or row["cost"] == cost)):
            return {"settled": False, "reason": "duplicate_receipt"}
        conflict = True
    elif counts:
        conflict = (bool(c.execute("SELECT 1 FROM leases WHERE receipt=?", (receipt_id,)).fetchone())
                    or (row["cost"] is not None and cost is not None and cost != row["cost"]))
    if conflict:
        c.execute("UPDATE leases SET conflict=?, updated_at=? WHERE lease_id=?", (receipt_id, time.time(), lid))
        if not active:
            return {"settled": False, "reason": "receipt_conflict"}
        counts, cost = None, None
    if not counts and not active:
        return {"settled": False, "reason": "usage_pending"}
    amount, prompt, completion = counts or (row["reserved"], 0, 0)
    crash, was_unknown = row["status"] == "charged_after_crash", row["status"] == "unknown"
    settled_inc = int(active or crash or was_unknown)
    unknown_delta = int(not counts) - int(not active and not crash)
    c.execute(
        "UPDATE totals SET spent=spent+?,prompt=prompt+?,completion=completion+?,"
        "unknown_usage=unknown_usage+?,settled=settled+?,charged_leases=charged_leases-? WHERE id=1",
        (amount - (row["charged"] or 0), prompt, completion, unknown_delta, settled_inc, int(crash)),
    )
    ph = phase if (phase in LIFECYCLE_PHASES) else row["phase"]
    wms = int(row["wait_ms"] or 0) + (int(wait_ms) if isinstance(wait_ms, int) and wait_ms > 0 else 0)
    c.execute(
        "UPDATE leases SET status='settled',charged=?,pending=?,receipt=?,prompt=?,completion=?,"
        "cost=coalesce(cost,?),payload_hash=coalesce(payload_hash,?),dispatch_state=?,"
        "phase=?,wait_ms=?,updated_at=? WHERE lease_id=?",
        (amount, int(not counts), receipt_id if counts else None, prompt, completion, cost,
         payload_hash if counts else None, "settled" if counts else "unknown", ph, wms, time.time(), lid),
    )
    return {
        "settled": not conflict, "charged": amount, "pending": not counts,
        "receiptId": receipt_id if counts else None, "invocation": row["invocation"],
        "costUsd": cost, **({"reason": "receipt_conflict"} if conflict else {}),
    }


def lifecycle_summary(c: sqlite3.Connection, goal_id: str | None = None) -> dict:
    phases = {p: {"tokens": 0, "calls": 0, "knownCostUsd": None, "unknownCostCalls": 0, "waitMs": 0}
              for p in LIFECYCLE_PHASES}
    where = "WHERE goal_id=?" if goal_id is not None else ""
    args = (goal_id,) if goal_id is not None else ()
    for r in c.execute(f"SELECT coalesce(phase,'attempt') AS ph, status, reserved, charged, cost, wait_ms FROM leases {where}", args):
        if r["status"] in ("cancelled", "reconciled_unused"):
            continue
        b = phases[r["ph"] if r["ph"] in phases else "attempt"]
        tok = int(r["reserved"] if r["status"] == "active" else (r["charged"] if r["charged"] is not None else r["reserved"]))
        b["tokens"] += tok
        b["calls"] += 1
        b["waitMs"] += int(r["wait_ms"] or 0)
        if r["cost"] is not None:
            b["knownCostUsd"] = round((b["knownCostUsd"] or 0.0) + float(r["cost"]), 10)
        else:
            b["unknownCostCalls"] += 1
    for r in c.execute(f"SELECT phase, tokens, cost_usd, wait_ms FROM lifecycle_events {where}", args):
        b = phases[r["phase"] if r["phase"] in phases else "attempt"]
        b["tokens"] += int(r["tokens"] or 0)
        b["waitMs"] += int(r["wait_ms"] or 0)
        if r["cost_usd"] is not None:
            b["knownCostUsd"] = round((b["knownCostUsd"] or 0.0) + float(r["cost_usd"]), 10)
    known_vals = [v["knownCostUsd"] for v in phases.values() if v["knownCostUsd"] is not None]
    total_cost = round(sum(known_vals), 10) if known_vals else None
    total_unknown = sum(v["unknownCostCalls"] for v in phases.values())
    return {
        "goalId": goal_id, "phases": phases,
        "totalTokens": sum(v["tokens"] for v in phases.values()),
        "totalCalls": sum(v["calls"] for v in phases.values()),
        "totalWaitMs": sum(v["waitMs"] for v in phases.values()),
        "knownCostUsd": total_cost, "unknownCostCalls": total_unknown,
        "costKnown": total_unknown == 0 and total_cost is not None,
    }


def rust_spend_verify(cap: int, held: int, spent: int, reserved: int, actual: int | None = None) -> dict | None:
    """Optional deterministic verification via existing Rust console-core 'spend' op (no Rust edits)."""
    try:
        import sys
        collector = str(Path(__file__).resolve().parents[1] / "collector")
        if collector not in sys.path:
            sys.path.insert(0, collector)
        import organization as org
        batch = org.core_decisions.batch
        if batch is None:
            return None
        bin_path = org._console_core_bin()
        if not bin_path or not Path(bin_path).exists():
            return None
        facts = {"op": "reserve" if actual is None else "settle",
                 "cap": str(cap), "held": str(held), "spent": str(spent), "reserved": str(reserved)}
        if actual is not None:
            facts["actual"] = str(actual)
        [res] = batch.run_batch(bin_path, [("spend", facts)], {"spend"}, (), 2)
        if res.get("status") == "ok" and isinstance(res.get("value"), dict):
            return res["value"]
    except Exception:
        return None
    return None


def reconcile_unused_in_tx(c: sqlite3.Connection, key: str, resolved_by: str) -> dict:
    row = c.execute("SELECT * FROM leases WHERE lease_id=? OR invocation=?", (key, key)).fetchone()
    if not row:
        return {"reconciled": False, "reason": "lease_not_found"}
    if row["status"] in ("cancelled", "reconciled_unused"):
        return {"reconciled": True, "alreadyReleased": True, "leaseId": row["lease_id"]}
    if row["receipt"] and not row["conflict"]:
        return {"reconciled": False, "reason": "already_settled_with_receipt"}
    held = int(row["charged"] or 0)
    crash = row["status"] == "charged_after_crash"
    was_unk = row["status"] == "unknown" or (row["status"] == "settled" and row["pending"])
    c.execute(
        "UPDATE totals SET spent=spent-?, unknown_usage=unknown_usage-?, charged_leases=charged_leases-? WHERE id=1",
        (held, int(was_unk), int(crash)),
    )
    c.execute(
        "UPDATE leases SET status='reconciled_unused', charged=0, pending=0, conflict=NULL,"
        " reconciled_by=?, updated_at=? WHERE lease_id=?",
        (resolved_by, time.time(), row["lease_id"]),
    )
    return {"reconciled": True, "releasedTokens": held, "leaseId": row["lease_id"],
            "invocation": row["invocation"], "resolvedBy": resolved_by}
