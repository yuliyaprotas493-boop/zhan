"""One durable token reservation per invocation. 'spent' includes provisional holds."""
from __future__ import annotations

import math
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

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


class BudgetLedger:
    def __init__(self, run_dir: str | Path, seed_spent: int = 0, *, token_cap=None, step_cap=None,
                 cost_capped=False, require_cost=False, seed_cost=0.0, seed_unknown_cost=0):
        self.path = Path(run_dir) / DB_NAME
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not valid_tokens(seed_spent):
            raise ValueError("invalid_seed_spent")
        with self._transaction(init=True) as c:
            c.execute("CREATE TABLE IF NOT EXISTS totals (id INTEGER PRIMARY KEY CHECK (id=1), spent INTEGER NOT NULL,"
                      " prompt INTEGER NOT NULL, completion INTEGER NOT NULL, unknown_usage INTEGER NOT NULL,"
                      " settled INTEGER NOT NULL, charged_leases INTEGER NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS leases (lease_id TEXT PRIMARY KEY, reserved INTEGER NOT NULL,"
                      " status TEXT NOT NULL, charged INTEGER, pid INTEGER, created REAL)")
            # Old settled rows cannot distinguish an exact charge from an unknown hold. Never refund them.
            fields = {r["name"] for r in c.execute("PRAGMA table_info(leases)")}
            for name, kind in (("invocation", "TEXT"), ("request_hash", "TEXT"), ("receipt", "TEXT"),
                               ("prompt", "INTEGER"), ("completion", "INTEGER"), ("cost", "REAL"),
                               ("pending", "INTEGER DEFAULT 0"), ("conflict", "TEXT")):
                if name not in fields:
                    c.execute(f"ALTER TABLE leases ADD COLUMN {name} {kind}")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS invocation_idx ON leases(invocation)")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS receipt_idx ON leases(receipt)")
            c.execute("INSERT OR IGNORE INTO totals VALUES (1, ?, 0, 0, 0, 0, 0)", (seed_spent,))
            c.execute("CREATE TABLE IF NOT EXISTS limits (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS legacy_cost (id INTEGER PRIMARY KEY, known REAL, missing INTEGER)")
            c.execute("INSERT OR IGNORE INTO legacy_cost VALUES (1,?,?)", (seed_cost, seed_unknown_cost))
            for flag, enabled in (("costCapped", cost_capped), ("requireCost", require_cost)):
                if enabled:
                    self._limit(c, flag, 1)
            for name, limit in (("tokens", token_cap), ("steps", step_cap)):
                if limit is not None:
                    self._limit(c, name, limit)

    @staticmethod
    def _limit(c, name, limit):
        if not valid_tokens(limit):
            raise ValueError("invalid_budget_limit")
        c.execute("INSERT INTO limits VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=min(value,excluded.value)",
                  (name, limit))

    @contextmanager
    def _transaction(self, *, init=False, read=False):
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            if init:
                c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("BEGIN" if read else "BEGIN IMMEDIATE")
            yield c
            c.commit()
        finally:
            c.close()

    def recover(self) -> dict:
        with self._transaction() as c:
            count, held = c.execute("SELECT count(*),coalesce(sum(reserved),0) FROM leases WHERE status='active'").fetchone()
            c.execute("UPDATE totals SET spent=spent+?, charged_leases=charged_leases+? WHERE id=1", (held, count))
            c.execute("UPDATE leases SET status='charged_after_crash', charged=reserved, pending=1 WHERE status='active'")
        return {"chargedLeases": count, "chargedTokens": held}

    def snapshot(self) -> dict:
        with self._transaction(read=True) as c:
            _, spent, prompt, completion, unknown, settled, charged = c.execute("SELECT * FROM totals WHERE id=1").fetchone()
            active, leases = c.execute("SELECT coalesce(sum(reserved),0),count(*) FROM leases WHERE status='active'").fetchone()
            pending, holds, conflicts, known, calls, cost, missing = c.execute("""
                SELECT count(*) FILTER (WHERE pending), coalesce(sum(charged) FILTER (WHERE pending),0),
                       count(conflict), coalesce(sum(charged) FILTER (WHERE receipt IS NOT NULL),0),
                       count(*), sum(cost), count(*) FILTER (WHERE cost IS NULL AND status!='active' AND invocation IS NOT NULL)
                FROM leases""").fetchone()
            limits = dict(c.execute("SELECT name,value FROM limits"))
            prior_cost, prior_missing = c.execute("SELECT known,missing FROM legacy_cost WHERE id=1").fetchone()
            if prior_cost:
                cost = (cost or 0) + prior_cost
            missing += prior_missing
        return {"spent": spent, "prompt": prompt, "completion": completion, "unknownUsage": unknown + charged,
                "settled": settled, "chargedLeases": charged, "activeReserved": active, "activeLeases": leases,
                "pendingCalls": pending, "pendingTokens": holds, "verifiedTokens": known, "conflicts": conflicts,
                "maxTotalTokens": limits.get("tokens"), "maxSteps": limits.get("steps"), "calls": calls,
                "requireCost": "requireCost" in limits, "costCapped": "costCapped" in limits,
                "knownCostUsd": cost, "costUnknownCalls": missing}

    def entries(self) -> dict:
        with self._transaction(read=True) as c:
            return {row["invocation"]: dict(row) for row in c.execute("SELECT * FROM leases WHERE invocation IS NOT NULL")}

    def lookup(self, invocation: str):
        with self._transaction(read=True) as c:
            row = c.execute("SELECT * FROM leases WHERE invocation=?", (invocation,)).fetchone()
            return dict(row) if row else None

    def reserve(self, need: int, cap: int, *, invocation=None, request_hash=None) -> tuple[bool, dict]:
        if not valid_tokens(need) or not need or not valid_tokens(cap):
            return False, {"reason": "invalid_token_reservation"}
        if invocation is None:
            invocation = uuid.uuid4().hex
        if not isinstance(invocation, str) or not invocation.strip() or len(invocation) > 256:
            return False, {"reason": "invalid_invocation"}
        with self._transaction() as c:
            prior = c.execute("SELECT * FROM leases WHERE invocation=?", (invocation,)).fetchone()
            if prior:
                same = prior["reserved"] == need and prior["request_hash"] == request_hash
                return False, {"reason": "duplicate_invocation" if same else "invocation_conflict",
                               "invocation": invocation, "leaseId": prior["lease_id"]}
            if c.execute("SELECT 1 FROM leases WHERE conflict IS NOT NULL").fetchone():
                return False, {"reason": "receipt_conflict_pending"}
            limits = dict(c.execute("SELECT name,value FROM limits"))
            if "costCapped" in limits:
                return False, {"reason": "cost_upper_bound_unavailable"}
            if "requireCost" in limits and c.execute("SELECT 1 FROM leases WHERE cost IS NULL").fetchone():
                return False, {"reason": "unknown_cost_fail_closed"}
            if "tokens" not in limits:
                self._limit(c, "tokens", cap)
            cap = min(cap, limits.get("tokens", cap))
            if "steps" in limits and c.execute("SELECT count(*) FROM leases").fetchone()[0] >= limits["steps"]:
                return False, {"reason": "step_budget_exhausted"}
            spent = c.execute("SELECT spent FROM totals WHERE id=1").fetchone()[0]
            active = c.execute("SELECT coalesce(sum(reserved),0) FROM leases WHERE status='active'").fetchone()[0]
            if spent + active + need > cap:
                return False, {"reason": "pre_call_token_reservation_exceeds_budget", "usedTokens": spent,
                               "alreadyReserved": active, "reservedTokens": need, "maxTotalTokens": cap}
            lid = uuid.uuid4().hex
            c.execute("INSERT INTO leases(lease_id,reserved,status,pid,created,invocation,request_hash)"
                      " VALUES (?, ?, 'active', ?, ?, ?, ?)", (lid, need, os.getpid(), time.time(), invocation, request_hash))
            return True, {"leaseId": lid, "invocation": invocation, "reservedTokens": need}

    def settle(self, lease_id: str, usage: dict | None, forwarded_ok: bool, *, receipt_id=None, cost=None) -> dict:
        """A transport error never proves non-dispatch. Only a verified receipt replaces a hold."""
        counts = usage_counts(usage) if forwarded_ok else None
        if type(cost) not in (float, int) or not 0 <= cost <= 1e308 or not math.isfinite(cost):
            cost = None
        with self._transaction() as c:
            row = c.execute("SELECT * FROM leases WHERE lease_id=?", (lease_id,)).fetchone()
            if not row or row["conflict"] or not row["invocation"] and row["status"] != "active":
                return {"settled": False, "reason": "lease_not_active"}
            active = row["status"] == "active"
            receipt_id = receipt_id or row["invocation"] or lease_id
            conflict = False
            if row["receipt"] and counts and row["receipt"] == receipt_id and row["cost"] is None and cost is not None:
                if counts == (row["charged"], row["prompt"], row["completion"]):
                    c.execute("UPDATE leases SET cost=? WHERE lease_id=?", (cost, lease_id))
                    return {"settled": True, "charged": row["charged"], "receiptId": receipt_id,
                            "invocation": row["invocation"], "pending": False}
            if row["receipt"]:
                if not counts or (row["receipt"] == receipt_id and counts == (row["charged"], row["prompt"], row["completion"])
                                  and (cost is None or row["cost"] == cost)):
                    return {"settled": False, "reason": "duplicate_receipt"}
                conflict = True
            elif counts:
                conflict = (bool(c.execute("SELECT 1 FROM leases WHERE receipt=?", (receipt_id,)).fetchone())
                            or (row["cost"] is not None and cost is not None and cost != row["cost"]))
            if conflict:
                c.execute("UPDATE leases SET conflict=? WHERE lease_id=?", (receipt_id, lease_id))
                if not active:
                    return {"settled": False, "reason": "receipt_conflict"}
                counts = None
                cost = None
            if not counts and not active:
                return {"settled": False, "reason": "usage_pending"}
            amount, prompt, completion = counts or (row["reserved"], 0, 0)
            crash = row["status"] == "charged_after_crash"
            c.execute("UPDATE totals SET spent=spent+?,prompt=prompt+?,completion=completion+?,"
                      "unknown_usage=unknown_usage+?,settled=settled+?,charged_leases=charged_leases-? WHERE id=1",
                      (amount - (row["charged"] or 0), prompt, completion, int(not counts) - int(not active and not crash),
                       int(active or crash), int(crash)))
            c.execute("UPDATE leases SET status='settled',charged=?,pending=?,receipt=?,prompt=?,completion=?,"
                      "cost=coalesce(cost,?) WHERE lease_id=?",
                      (amount, int(not counts), receipt_id if counts else None, prompt, completion, cost, lease_id))
            return {"settled": not conflict, "charged": amount, "pending": not counts,
                    "receiptId": receipt_id if counts else None, "invocation": row["invocation"],
                    **({"reason": "receipt_conflict"} if conflict else {})}
