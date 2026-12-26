"""One durable token/pool/member-lease reservation per invocation. 'spent' includes provisional holds."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
import weakref
from contextlib import contextmanager
from pathlib import Path

from miniswe_adapter.budget_ledger_ops import (
    ACTIVE_LEASE_FILTER,
    LIFECYCLE_PHASES,
    check_member_lease,
    check_pool_quota,
    lifecycle_summary,
    member_leases_snapshot,
    migrate_schema,
    pools_snapshot,
    reconcile_unused_in_tx,
    settle_in_tx,
    valid_cost,
)

DB_NAME = "budget-ledger.sqlite3"
MAX_INT = 2**63 - 1


def valid_tokens(n):
    return type(n) is int and 0 <= n <= MAX_INT


def usage_counts(usage):
    if not isinstance(usage, dict):
        return None
    prompt = usage.get("prompt_tokens", usage.get("input_tokens", 0))
    completion = usage.get("completion_tokens", usage.get("output_tokens", 0))
    total = usage.get("total_tokens")
    if all(map(valid_tokens, (total, prompt, completion))) and prompt + completion <= total:
        return total, prompt, completion
    return None


def _close_conns(conns: list[sqlite3.Connection], lock: threading.Lock) -> None:
    with lock:
        items = list(conns)
        conns.clear()
    for c in items:
        try:
            c.close()
        except sqlite3.Error:
            pass


class BudgetLedger:
    def __init__(self, run_dir: str | Path, seed_spent: int = 0, *, token_cap=None, step_cap=None,
                 cost_capped=False, cost_cap_usd: float | None = None, require_cost=False,
                 seed_cost=0.0, seed_unknown_cost=0):
        self.path = Path(run_dir) / DB_NAME
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not valid_tokens(seed_spent):
            raise ValueError("invalid_seed_spent")
        if cost_cap_usd is not None and not valid_cost(cost_cap_usd):
            raise ValueError("invalid_cost_cap_usd")
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._conns: list[sqlite3.Connection] = []
        self._finalizer = weakref.finalize(self, _close_conns, self._conns, self._conns_lock)
        self._db_ops = 0
        self._drained = False
        with self._transaction(init=True) as c:
            from .resource_vector import init as init_vector
            init_vector(c)
            migrate_schema(c, seed_spent, float(seed_cost or 0.0), int(seed_unknown_cost or 0))
            for flag, enabled in (("costCapped", bool(cost_capped or cost_cap_usd is not None)),
                                  ("requireCost", bool(require_cost or cost_cap_usd is not None))):
                if enabled:
                    self._limit(c, flag, 1)
            for name, limit in (("tokens", token_cap), ("steps", step_cap)):
                if limit is not None:
                    self._limit(c, name, limit)
            if cost_cap_usd is not None:
                c.execute(
                    "INSERT INTO float_limits VALUES ('costCapUsd', ?)"
                    " ON CONFLICT(name) DO UPDATE SET value=min(value, excluded.value)",
                    (float(cost_cap_usd),),
                )

    @staticmethod
    def _limit(c, name, limit):
        if not valid_tokens(limit):
            raise ValueError("invalid_budget_limit")
        c.execute(
            "INSERT INTO limits VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=min(value,excluded.value)",
            (name, limit),
        )

    def _get_conn(self, *, init: bool = False) -> sqlite3.Connection:
        c = None if self._drained else getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA busy_timeout=30000")
            c.execute("PRAGMA synchronous=FULL")
            if init:
                c.execute("PRAGMA journal_mode=WAL")
            self._local.conn = c
            with self._conns_lock:
                self._conns.append(c)
        elif init:
            c.execute("PRAGMA journal_mode=WAL")
        return c

    def close(self) -> None:
        self._drained = True
        _close_conns(self._conns, self._conns_lock)
        if hasattr(self._local, "conn"):
            self._local.conn = None

    @contextmanager
    def _transaction(self, *, init=False, read=False):
        c = self._get_conn(init=init)
        self._db_ops += 1
        c.execute("BEGIN" if read else "BEGIN IMMEDIATE")
        try:
            yield c
            c.commit()
        except BaseException:
            try:
                c.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            if self._drained:
                self._local.conn = None
                with self._conns_lock:
                    self._conns.remove(c)
                c.close()

    def configure_pools(self, pools: dict[str, dict]) -> dict:
        with self._transaction() as c:
            for name, cfg in pools.items():
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("invalid_pool_name")
                floor = int(cfg.get("reserved_floor", cfg.get("reservedFloor", 0)) or 0)
                max_t = cfg.get("max_tokens", cfg.get("maxTokens"))
                max_s = cfg.get("max_steps", cfg.get("maxSteps"))
                max_c = cfg.get("max_cost_usd", cfg.get("maxCostUsd"))
                protected = 1 if cfg.get("protected", floor > 0) else 0
                if not valid_tokens(floor) or (max_t is not None and not valid_tokens(max_t)):
                    raise ValueError("invalid_pool_token_limit")
                if max_s is not None and not valid_tokens(max_s):
                    raise ValueError("invalid_pool_step_limit")
                if max_c is not None and not valid_cost(max_c):
                    raise ValueError("invalid_pool_cost_limit")
                c.execute(
                    "INSERT INTO pools(name,reserved_floor,max_tokens,max_steps,max_cost_usd,protected)"
                    " VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET"
                    " reserved_floor=excluded.reserved_floor, max_tokens=excluded.max_tokens,"
                    " max_steps=excluded.max_steps, max_cost_usd=excluded.max_cost_usd, protected=excluded.protected",
                    (name, floor, max_t, max_s, float(max_c) if max_c is not None else None, protected),
                )
        return self.snapshot()["pools"]

    def create_member_lease(self, member_id: str, max_tokens: int, *, max_steps: int | None = None,
                            pool: str = "execution", max_cost_usd: float | None = None,
                            lease_key: str | None = None) -> dict:
        if not isinstance(member_id, str) or not member_id.strip() or not valid_tokens(max_tokens):
            raise ValueError("invalid_member_lease")
        if max_steps is not None and not valid_tokens(max_steps):
            raise ValueError("invalid_member_step_limit")
        if max_cost_usd is not None and not valid_cost(max_cost_usd):
            raise ValueError("invalid_member_cost_limit")
        key = lease_key or uuid.uuid4().hex
        with self._transaction() as c:
            c.execute(
                "INSERT INTO member_leases(member_id,lease_key,pool,max_tokens,max_steps,max_cost_usd,active,created)"
                " VALUES(?,?,?,?,?,?,1,?) ON CONFLICT(member_id) DO UPDATE SET"
                " lease_key=excluded.lease_key, pool=excluded.pool, max_tokens=excluded.max_tokens,"
                " max_steps=excluded.max_steps, max_cost_usd=excluded.max_cost_usd, active=1",
                (member_id, key, pool, max_tokens, max_steps,
                 float(max_cost_usd) if max_cost_usd is not None else None, time.time()),
            )
        return {"memberId": member_id, "leaseKey": key, "pool": pool, "maxTokens": max_tokens,
                "maxSteps": max_steps, "maxCostUsd": max_cost_usd, "active": True}

    def release_member_lease(self, member_id: str) -> bool:
        with self._transaction() as c:
            return c.execute("UPDATE member_leases SET active=0 WHERE member_id=?", (member_id,)).rowcount > 0

    def recover(self) -> dict:
        with self._transaction() as c:
            count, held = c.execute(
                "SELECT count(*),coalesce(sum(reserved),0) FROM leases WHERE status='active'"
            ).fetchone()
            c.execute("UPDATE totals SET spent=spent+?, charged_leases=charged_leases+? WHERE id=1", (held, count))
            c.execute(
                "UPDATE leases SET status='charged_after_crash', charged=reserved, pending=1,"
                " dispatch_state='crashed', updated_at=? WHERE status='active'",
                (time.time(),),
            )
        return {"chargedLeases": count, "chargedTokens": held}

    def snapshot(self) -> dict:
        with self._transaction(read=True) as c:
            _, spent, prompt, completion, unknown, settled, charged = c.execute("SELECT * FROM totals WHERE id=1").fetchone()
            active, leases = c.execute("SELECT coalesce(sum(reserved),0),count(*) FROM leases WHERE status='active'").fetchone()
            pending, holds, conflicts, known, calls, cost, missing = c.execute(f"""
                SELECT count(*) FILTER (WHERE pending), coalesce(sum(charged) FILTER (WHERE pending),0),
                       count(conflict), coalesce(sum(charged) FILTER (WHERE receipt IS NOT NULL),0),
                       count(*) FILTER (WHERE {ACTIVE_LEASE_FILTER}),
                       sum(CASE WHEN {ACTIVE_LEASE_FILTER} THEN cost ELSE NULL END),
                       count(*) FILTER (WHERE cost IS NULL AND status NOT IN ('active','cancelled','reconciled_unused')
                                        AND invocation IS NOT NULL)
                FROM leases""").fetchone()
            limits = dict(c.execute("SELECT name,value FROM limits"))
            flimits = dict(c.execute("SELECT name,value FROM float_limits"))
            prior_cost, prior_missing = c.execute("SELECT known,missing FROM legacy_cost WHERE id=1").fetchone()
            if prior_cost:
                cost = (cost or 0.0) + prior_cost
            missing += prior_missing
            cap = limits.get("tokens")
            pools, mleases = pools_snapshot(c, cap, spent, active), member_leases_snapshot(c)
        return {
            "spent": spent, "prompt": prompt, "completion": completion, "unknownUsage": unknown + charged,
            "settled": settled, "chargedLeases": charged, "activeReserved": active, "activeLeases": leases,
            "pendingCalls": pending, "pendingTokens": holds, "verifiedTokens": known, "conflicts": conflicts,
            "maxTotalTokens": cap, "maxSteps": limits.get("steps"), "calls": calls,
            "remainingTokens": max(0, cap - spent - active) if cap is not None else None,
            "requireCost": "requireCost" in limits, "costCapped": "costCapped" in limits,
            "costCapUsd": flimits.get("costCapUsd"), "knownCostUsd": cost, "costUnknownCalls": missing,
            "pools": pools, "memberLeases": mleases,
        }

    def entries(self) -> dict:
        with self._transaction(read=True) as c:
            return {row["invocation"]: dict(row) for row in c.execute("SELECT * FROM leases WHERE invocation IS NOT NULL")}

    def lookup(self, key: str):
        with self._transaction(read=True) as c:
            row = c.execute("SELECT * FROM leases WHERE invocation=? OR lease_id=?", (key, key)).fetchone()
            return dict(row) if row else None

    def reserve(self, need: int, cap: int, *, invocation=None, request_hash=None, pool: str = "execution",
                member_id: str | None = None, goal_id: str | None = None, phase: str = "attempt",
                max_cost_usd: float | None = None, vector=None) -> tuple[bool, dict]:
        if not valid_tokens(need) or (not need and not vector) or not valid_tokens(cap):
            return False, {"reason": "invalid_token_reservation"}
        if invocation is None:
            invocation = uuid.uuid4().hex
        if not isinstance(invocation, str) or not invocation.strip() or len(invocation) > 256:
            return False, {"reason": "invalid_invocation"}
        if max_cost_usd is not None and not valid_cost(max_cost_usd):
            return False, {"reason": "invalid_cost_upper_bound"}
        ph = phase if phase in LIFECYCLE_PHASES else "attempt"
        with self._transaction() as c:
            prior = c.execute("SELECT * FROM leases WHERE invocation=?", (invocation,)).fetchone()
            if prior:
                same = prior["reserved"] == need and prior["request_hash"] == request_hash
                return False, {"reason": "duplicate_invocation" if same else "invocation_conflict",
                               "invocation": invocation, "leaseId": prior["lease_id"], "status": prior["status"]}
            if c.execute("SELECT 1 FROM leases WHERE conflict IS NOT NULL").fetchone():
                return False, {"reason": "receipt_conflict_pending"}
            limits = dict(c.execute("SELECT name,value FROM limits"))
            flimits = dict(c.execute("SELECT name,value FROM float_limits"))
            if "costCapped" in limits:
                if max_cost_usd is None or "costCapUsd" not in flimits:
                    return False, {"reason": "cost_upper_bound_unavailable"}
                cost_used = c.execute(
                    f"SELECT coalesce(sum(CASE WHEN status='active' THEN coalesce(max_cost_usd, 0.0)"
                    f" ELSE coalesce(cost, max_cost_usd, 0.0) END), 0.0) FROM leases WHERE {ACTIVE_LEASE_FILTER}"
                ).fetchone()[0]
                prior_cost = c.execute("SELECT known FROM legacy_cost WHERE id=1").fetchone()[0] or 0.0
                if float(cost_used) + float(prior_cost) + float(max_cost_usd) > float(flimits["costCapUsd"]) + 1e-12:
                    return False, {"reason": "cost_budget_exhausted", "costCapUsd": flimits["costCapUsd"],
                                   "costUsedUsd": float(cost_used) + float(prior_cost), "maxCostUsd": float(max_cost_usd)}
            if "requireCost" in limits and c.execute(f"SELECT 1 FROM leases WHERE cost IS NULL AND {ACTIVE_LEASE_FILTER}").fetchone():
                return False, {"reason": "unknown_cost_fail_closed"}
            if "tokens" not in limits:
                self._limit(c, "tokens", cap)
            cap = min(cap, limits.get("tokens", cap))
            if "steps" in limits and c.execute(f"SELECT count(*) FROM leases WHERE {ACTIVE_LEASE_FILTER}").fetchone()[0] >= limits["steps"]:
                return False, {"reason": "step_budget_exhausted"}
            spent = c.execute("SELECT spent FROM totals WHERE id=1").fetchone()[0]
            active = c.execute("SELECT coalesce(sum(reserved),0) FROM leases WHERE status='active'").fetchone()[0]
            amounts = ({r["pool_id"]: r["amount"] for r in vector[2] if r["unit"] == "tokens"}
                       if vector else {pool: need})
            if sum(amounts.values()) != need:
                return False, {"reason": "invalid_vector"}
            for name, amount in amounts.items():
                ok_pool, pool_err = check_pool_quota(c, name, amount, cap, spent, active, amounts)
                if not ok_pool:
                    return False, pool_err
            if member_id is not None:
                ok_mem, mem_err = check_member_lease(c, member_id, pool, need, max_cost_usd)
                if not ok_mem:
                    return False, mem_err
            lid, now = uuid.uuid4().hex, time.time()
            if vector:
                from .resource_vector import allocate
                if not allocate(c, lid, vector):
                    return False, {"reason": "resource_limit"}
            c.execute(
                "INSERT INTO leases(lease_id,reserved,status,pid,created,invocation,request_hash,"
                "dispatch_state,pool,member_id,goal_id,phase,max_cost_usd,updated_at)"
                " VALUES (?, ?, 'active', ?, ?, ?, ?, 'reserved_unsent', ?, ?, ?, ?, ?, ?)",
                (lid, need, os.getpid(), now, invocation, request_hash, pool, member_id, goal_id, ph,
                 float(max_cost_usd) if max_cost_usd is not None else None, now),
            )
            return True, {"leaseId": lid, "invocation": invocation, "reservedTokens": need,
                          "pool": pool, "memberId": member_id, "phase": ph}

    def mark_dispatched(self, key: str, *, binding=None) -> dict:
        """Grant send permission only to the caller that atomically moves reserved_unsent -> dispatched."""
        with self._transaction() as c:
            row = c.execute("SELECT * FROM leases WHERE lease_id=? OR invocation=?", (key, key)).fetchone()
            if not row:
                return {"ok": False, "reason": "lease_not_found", "status": "conflict", "code": "NOT_FOUND"}
            cur = c.execute(
                "UPDATE leases SET dispatch_state='dispatched', updated_at=? "
                "WHERE lease_id=? AND status='active' "
                "AND (dispatch_state IS NULL OR dispatch_state='reserved_unsent')",
                (time.time(), row["lease_id"]),
            )
            if cur.rowcount == 1:
                if binding is not None:
                    c.execute("INSERT INTO port_bindings VALUES(?,?,?,?,?,?)",
                              (row["lease_id"],row["invocation"],row["request_hash"],*binding))
                return {"ok": True, "leaseId": row["lease_id"], "invocation": row["invocation"],
                        "dispatchState": "dispatched", "status": "ok", "code": "OK"}
            fresh = c.execute("SELECT status, dispatch_state FROM leases WHERE lease_id=?", (row["lease_id"],)).fetchone()
            state = fresh["dispatch_state"] if fresh else None
            if fresh and fresh["status"] == "active" and state == "dispatched":
                return {"ok": False, "reason": "already_dispatched", "status": "conflict", "code": "ALREADY_MARKED",
                        "leaseId": row["lease_id"], "invocation": row["invocation"], "dispatchState": state}
            return {"ok": False, "reason": "lease_not_active", "status": "conflict", "code": "NOT_SENDABLE",
                    "leaseId": row["lease_id"], "invocation": row["invocation"],
                    "leaseStatus": fresh["status"] if fresh else None, "dispatchState": state}

    def cancel_unsent(self, key: str, *, reason: str = "unsent_abort") -> dict:
        """Safely release a reservation ONLY if proven never dispatched."""
        with self._transaction() as c:
            row = c.execute("SELECT * FROM leases WHERE lease_id=? OR invocation=?", (key, key)).fetchone()
            if not row:
                return {"cancelled": False, "reason": "lease_not_found"}
            if row["status"] == "cancelled":
                return {"cancelled": True, "alreadyCancelled": True, "leaseId": row["lease_id"], "releasedTokens": 0}
            if row["status"] != "active":
                return {"cancelled": False, "reason": f"cannot_cancel_status_{row['status']}", "status": row["status"]}
            if (row["dispatch_state"] or "reserved_unsent") != "reserved_unsent":
                return {"cancelled": False, "reason": "already_dispatched_cannot_release", "dispatchState": row["dispatch_state"]}
            c.execute(
                "UPDATE leases SET status='cancelled', charged=0, pending=0, dispatch_state='cancelled_unsent',"
                " reconciled_by=?, updated_at=? WHERE lease_id=?",
                (reason, time.time(), row["lease_id"]),
            )
            return {"cancelled": True, "releasedTokens": int(row["reserved"]),
                    "leaseId": row["lease_id"], "invocation": row["invocation"]}

    def mark_unknown(self, key: str, *, reason: str = "outcome_unknown") -> dict:
        """Conservatively retain reservation when outcome is unknown (disconnect, timeout, crash)."""
        with self._transaction() as c:
            row = c.execute("SELECT * FROM leases WHERE lease_id=? OR invocation=?", (key, key)).fetchone()
            if not row:
                return {"ok": False, "reason": "lease_not_found"}
            if row["status"] in ("unknown", "charged_after_crash"):
                return {"ok": True, "alreadyUnknown": True, "leaseId": row["lease_id"],
                        "heldTokens": int(row["charged"] or row["reserved"]), "pending": True}
            if row["status"] != "active":
                return {"ok": False, "reason": f"cannot_mark_unknown_status_{row['status']}", "status": row["status"]}
            held = int(row["reserved"])
            c.execute("UPDATE totals SET spent=spent+?, unknown_usage=unknown_usage+1 WHERE id=1", (held,))
            c.execute(
                "UPDATE leases SET status='unknown', charged=?, pending=1, dispatch_state='unknown',"
                " reconciled_by=?, updated_at=? WHERE lease_id=?",
                (held, reason, time.time(), row["lease_id"]),
            )
            return {"ok": True, "leaseId": row["lease_id"], "invocation": row["invocation"],
                    "heldTokens": held, "pending": True, "reason": reason}

    def settle(self, lease_id: str, usage: dict | None, forwarded_ok: bool, *, receipt_id=None,
               cost=None, payload_hash: str | None = None, phase: str | None = None,
               wait_ms: int | None = None) -> dict:
        counts = usage_counts(usage) if forwarded_ok else None
        cval = float(cost) if valid_cost(cost) else None
        with self._transaction() as c:
            return settle_in_tx(c, lease_id, counts, receipt_id, cval, payload_hash, phase, wait_ms)

    def reconcile(self, key: str, *, usage: dict | None = None, cost=None, receipt_id: str | None = None,
                  payload_hash: str | None = None, resolved_by: str = "operator", release_unused: bool = False) -> dict:
        if release_unused:
            with self._transaction() as c:
                return reconcile_unused_in_tx(c, key, resolved_by)
        res = self.settle(key, usage, True, receipt_id=receipt_id, cost=cost, payload_hash=payload_hash)
        if res.get("settled"):
            with self._transaction() as c:
                c.execute("UPDATE leases SET reconciled_by=?, updated_at=? WHERE lease_id=? OR invocation=?",
                          (resolved_by, time.time(), key, key))
            return {"reconciled": True, **res, "resolvedBy": resolved_by}
        return {"reconciled": False, **res}

    def record_lifecycle_event(self, goal_id: str, phase: str, *, tokens: int = 0, cost_usd: float | None = None,
                               wait_ms: int = 0, invocation: str | None = None, note: str | None = None) -> dict:
        ph = phase if phase in LIFECYCLE_PHASES else "attempt"
        if not valid_tokens(tokens) or not valid_tokens(wait_ms):
            raise ValueError("invalid_lifecycle_metrics")
        cval = float(cost_usd) if valid_cost(cost_usd) else None
        with self._transaction() as c:
            c.execute(
                "INSERT INTO lifecycle_events(goal_id,phase,tokens,cost_usd,wait_ms,invocation,note,created)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (goal_id, ph, tokens, cval, wait_ms, invocation, note, time.time()),
            )
        return {"goalId": goal_id, "phase": ph, "tokens": tokens, "costUsd": cval, "waitMs": wait_ms}

    def lifecycle_summary(self, goal_id: str | None = None) -> dict:
        with self._transaction(read=True) as c:
            return lifecycle_summary(c, goal_id)
