"""Batch 2 B port: orca.budget_bridge.build_port / handle. No network, no construction-time work."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from miniswe_adapter.budget_ledger import BudgetLedger

VERSION = "zhan.batch2.v1"
OPS = {
    "reserve": ("resources", "request_hash"),
    "mark_sending": ("reservation_id", "control_lease_id", "epoch"),
    "settle": ("reservation_id", "receipt_ref", "usage"),
    "hold": ("reservation_id", "reason"),
    "release": ("reservation_id", "unsent_proof_ref"),
    "lookup": (),
}
KEY_TEXT = ("org_id", "project_id", "goal_id", "unit_id", "attempt_id", "invocation_id")
UNIT_RX = re.compile(r"tokens|steps|slots|bytes|ms|money:[A-Z]{3}:[0-9]+")


def _text(v):
    return isinstance(v, str) and bool(v.strip())


def _resources(rows, *, usage=False):
    if not isinstance(rows, list):
        return False
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"pool_id", "unit", "amount"}:
            return False
        pair = (row["pool_id"], row["unit"])
        if not _text(pair[0]) or not isinstance(pair[1], str) or not UNIT_RX.fullmatch(pair[1]) or pair in seen:
            return False
        amount = row["amount"]
        if amount is None:
            if not usage:
                return False
        elif type(amount) is not int or amount < 0:
            return False
        seen.add(pair)
    return True


def _key_ok(k):
    if not isinstance(k, dict) or set(k) != {"org_id", "project_id", "goal_id", "revision", "unit_id", "attempt_id", "invocation_id"}:
        return False
    if not all(_text(k[x]) for x in KEY_TEXT):
        return False
    return type(k["revision"]) is int and k["revision"] >= 1


def _state_of(row):
    if row is None:
        return "absent"
    status = row["status"]
    dispatch = row["dispatch_state"] or "reserved_unsent"
    if status in ("cancelled", "reconciled_unused"):
        return "released"
    if status == "settled" and not row["pending"]:
        return "settled"
    if status in ("unknown", "charged_after_crash") or (status == "settled" and row["pending"]) or row["conflict"]:
        return "held"
    if status == "active" and dispatch == "dispatched":
        return "sending"
    if status == "active":
        return "reserved"
    return "held"


def _usage_of(row):
    if row is None or row["charged"] is None or row["pending"]:
        return None
    return [{"pool_id": row["pool"] or "execution", "unit": "tokens", "amount": int(row["charged"])}]


class BudgetPort:
    def __init__(self, root: Path, deps: dict):
        self.root = Path(root)
        self.deps = deps if isinstance(deps, dict) else {}
        cap = self.deps.get("token_cap", 10**12)
        self.ledger = BudgetLedger(self.root, token_cap=int(cap))
        with self.ledger._transaction() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS port_bindings ("
                "reservation_id TEXT PRIMARY KEY, invocation_id TEXT NOT NULL, request_hash TEXT,"
                "revision INTEGER, control_lease_id TEXT, epoch INTEGER)"
            )

    def _reply(self, msg, status, code, data=None):
        return {"v": VERSION, "op": msg.get("op"), "key": msg.get("key"),
                "status": status, "code": code, "data": data or {}}

    def handle(self, message):
        msg = message if isinstance(message, dict) else {}
        if set(msg) != {"v", "op", "key", "data"} or msg.get("v") != VERSION:
            return self._reply(msg, "denied", "INVALID_CONTRACT")
        op = msg.get("op")
        if op not in OPS or not _key_ok(msg.get("key")) or not isinstance(msg.get("data"), dict):
            return self._reply(msg, "denied", "INVALID_CONTRACT")
        data = msg["data"]
        if any(name not in data for name in OPS[op]):
            return self._reply(msg, "denied", "INVALID_CONTRACT")
        if op == "reserve":
            if not _resources(data["resources"]) or not isinstance(data["request_hash"], str) or not re.fullmatch(r"[0-9a-f]{64}", data["request_hash"]):
                return self._reply(msg, "denied", "INVALID_CONTRACT")
            return self._reserve(msg)
        if op == "mark_sending":
            if not _text(data["reservation_id"]) or not _text(data["control_lease_id"]) or type(data["epoch"]) is not int or data["epoch"] < 0:
                return self._reply(msg, "denied", "INVALID_CONTRACT")
            return self._mark(msg)
        if op == "settle":
            if not _text(data["reservation_id"]) or not _text(data["receipt_ref"]) or not _resources(data["usage"], usage=True):
                return self._reply(msg, "denied", "INVALID_CONTRACT")
            return self._settle(msg)
        if op == "hold":
            if not _text(data["reservation_id"]) or not _text(data["reason"]):
                return self._reply(msg, "denied", "INVALID_CONTRACT")
            return self._hold(msg)
        if op == "release":
            if not _text(data["reservation_id"]) or not _text(data["unsent_proof_ref"]):
                return self._reply(msg, "denied", "INVALID_CONTRACT")
            return self._release(msg)
        return self._lookup(msg)

    def _bind(self, c, reservation_id):
        return c.execute("SELECT * FROM port_bindings WHERE reservation_id=?", (reservation_id,)).fetchone()

    def _row_for(self, reservation_id, invocation_id):
        row = self.ledger.lookup(reservation_id)
        if not row:
            return None
        if row["invocation"] != invocation_id and row["lease_id"] != reservation_id:
            return None
        if row["invocation"] != invocation_id:
            return None
        return row

    def _reserve(self, msg):
        key, data = msg["key"], msg["data"]
        tokens = None
        pool = "execution"
        for item in data["resources"]:
            if item["unit"] == "tokens":
                tokens = item["amount"]
                if item["pool_id"] in ("execution", "review", "rework"):
                    pool = item["pool_id"]
        if tokens is None or tokens <= 0:
            return self._reply(msg, "denied", "COST_UPPER_BOUND_UNAVAILABLE")
        inv = key["invocation_id"]
        prior = self.ledger.lookup(inv)
        if prior:
            if prior["request_hash"] != data["request_hash"]:
                return self._reply(msg, "conflict", "ID_CONFLICT")
            state = _state_of(prior)
            if state != "reserved":
                return self._reply(msg, "conflict", "ALREADY_MARKED" if state == "sending" else "ID_CONFLICT",
                                   {"reservation_id": prior["lease_id"], "state": state})
            return self._reply(msg, "ok", "OK", {"reservation_id": prior["lease_id"], "state": "reserved"})
        ok, info = self.ledger.reserve(tokens, int(self.deps.get("token_cap", 10**12)),
                                       invocation=inv, request_hash=data["request_hash"],
                                       pool=pool, goal_id=key["goal_id"])
        if not ok:
            if info.get("reason") in ("duplicate_invocation", "invocation_conflict"):
                again = self.ledger.lookup(inv)
                if again and again["request_hash"] == data["request_hash"] and _state_of(again) == "reserved":
                    return self._reply(msg, "ok", "OK", {"reservation_id": again["lease_id"], "state": "reserved"})
                return self._reply(msg, "conflict", "ID_CONFLICT")
            return self._reply(msg, "denied", "BUDGET_EXHAUSTED", {"reason": info.get("reason")})
        with self.ledger._transaction() as c:
            c.execute(
                "INSERT OR REPLACE INTO port_bindings(reservation_id,invocation_id,request_hash,revision) VALUES (?,?,?,?)",
                (info["leaseId"], inv, data["request_hash"], key["revision"]),
            )
        return self._reply(msg, "ok", "OK", {"reservation_id": info["leaseId"], "state": "reserved"})

    def _mark(self, msg):
        key, data = msg["key"], msg["data"]
        row = self._row_for(data["reservation_id"], key["invocation_id"])
        if row is None:
            return self._reply(msg, "denied", "NOT_FOUND")
        with self.ledger._transaction() as c:
            bind = self._bind(c, row["lease_id"])
            if bind and bind["revision"] is not None and key["revision"] < bind["revision"]:
                return self._reply(msg, "conflict", "STALE_VERSION")
            if bind and bind["epoch"] is not None and data["epoch"] < bind["epoch"]:
                return self._reply(msg, "conflict", "STALE_VERSION")
        grant = self.ledger.mark_dispatched(row["lease_id"])
        if grant.get("ok") is True:
            with self.ledger._transaction() as c:
                c.execute(
                    "INSERT INTO port_bindings(reservation_id,invocation_id,request_hash,revision,control_lease_id,epoch)"
                    " VALUES (?,?,?,?,?,?) ON CONFLICT(reservation_id) DO UPDATE SET"
                    " control_lease_id=excluded.control_lease_id, epoch=excluded.epoch",
                    (row["lease_id"], key["invocation_id"], row["request_hash"], key["revision"],
                     data["control_lease_id"], data["epoch"]),
                )
            return self._reply(msg, "ok", "OK", {"state": "sending"})
        if grant.get("code") == "ALREADY_MARKED":
            return self._reply(msg, "conflict", "ALREADY_MARKED")
        return self._reply(msg, "conflict", grant.get("code") or "NOT_SENDABLE")

    def _settle(self, msg):
        key, data = msg["key"], msg["data"]
        row = self._row_for(data["reservation_id"], key["invocation_id"])
        if row is None:
            return self._reply(msg, "denied", "NOT_FOUND")
        tokens = None
        unknown = False
        for item in data["usage"]:
            if item["unit"] == "tokens":
                if item["amount"] is None:
                    unknown = True
                else:
                    tokens = item["amount"]
        if unknown or tokens is None:
            held = self.ledger.mark_unknown(row["lease_id"], reason="usage_unknown")
            if held.get("ok") or _state_of(self.ledger.lookup(row["lease_id"])) == "held":
                return self._reply(msg, "ok", "OK", {"state": "held"})
            return self._reply(msg, "unknown", "OUTCOME_UNKNOWN")
        res = self.ledger.settle(row["lease_id"], {"total_tokens": tokens, "prompt_tokens": 0, "completion_tokens": tokens},
                                 True, receipt_id=data["receipt_ref"])
        if res.get("reason") == "receipt_conflict":
            return self._reply(msg, "conflict", "RECEIPT_CONFLICT", {"state": "held"})
        if res.get("reason") == "duplicate_receipt":
            return self._reply(msg, "ok", "OK", {"state": "settled"})
        if res.get("settled"):
            return self._reply(msg, "ok", "OK", {"state": "held" if res.get("pending") else "settled"})
        return self._reply(msg, "conflict", "NOT_SETTLED")

    def _hold(self, msg):
        row = self._row_for(msg["data"]["reservation_id"], msg["key"]["invocation_id"])
        if row is None:
            return self._reply(msg, "denied", "NOT_FOUND")
        res = self.ledger.mark_unknown(row["lease_id"], reason=msg["data"]["reason"])
        if res.get("ok") or _state_of(self.ledger.lookup(row["lease_id"])) == "held":
            return self._reply(msg, "ok", "OK", {"state": "held"})
        return self._reply(msg, "conflict", "NOT_HOLDABLE")

    def _release(self, msg):
        row = self._row_for(msg["data"]["reservation_id"], msg["key"]["invocation_id"])
        if row is None:
            return self._reply(msg, "denied", "NOT_FOUND")
        res = self.ledger.cancel_unsent(row["lease_id"], reason=msg["data"]["unsent_proof_ref"])
        if res.get("cancelled"):
            return self._reply(msg, "ok", "OK", {"state": "released"})
        return self._reply(msg, "conflict", "NOT_UNSENT")

    def _lookup(self, msg):
        row = self.ledger.lookup(msg["key"]["invocation_id"])
        state = _state_of(row)
        return self._reply(msg, "ok", "OK", {
            "state": state,
            "reservation_id": None if row is None else row["lease_id"],
            "usage": _usage_of(row),
        })


def build_port(*, root, deps):
    return BudgetPort(Path(root), deps or {})
