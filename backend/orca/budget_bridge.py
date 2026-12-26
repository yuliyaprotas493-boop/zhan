"""Minimal unified budget adapter for the master integrator (Orca + Stage G + miniswe_adapter).

Single authority per resource & unit (no double deduction):
- Money / Credit (CNY/USD/CREDIT micros): Orca spend_account when enabled (else optional BudgetLedger USD cap).
- Tokens / Steps / Protected Pools / Per-Member Leases / Lifecycle: BudgetLedger (SQLite WAL).
- Concurrency Slots: bounded slot pool (pool_capacity or local semaphore).
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
ORCA_DIR = Path(__file__).resolve().parent
for p in (str(BACKEND), str(ORCA_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from miniswe_adapter.budget_ledger import BudgetLedger  # noqa: E402
from miniswe_adapter.budget_ledger_ops import rust_spend_verify  # noqa: E402
import spend_account  # noqa: E402


@dataclass(frozen=True)
class ReserveRequest:
    call_id: str
    tokens: int
    pool: str = "execution"
    member_id: str | None = None
    goal_id: str | None = None
    phase: str = "attempt"
    request_hash: str | None = None
    max_cost_usd: float | None = None
    binding: dict[str, Any] | None = None
    source: dict[str, Any] | None = None
    orca_scope: Any = None
    allow_degrade: bool = False
    min_tokens: int | None = None
    allow_pause: bool = False


class BudgetBridge:
    """Minimal adapter exposing reserve, query, settle, mark_unknown, reconcile, and cancel."""

    def __init__(
        self,
        ledger_dir: str | Path,
        *,
        token_cap: int,
        step_cap: int | None = None,
        cost_cap_usd: float | None = None,
        require_known_cost: bool = False,
        orca_root: str | Path | None = None,
        pools: dict[str, dict] | None = None,
        max_concurrency: int | None = None,
        verify_with_rust: bool = False,
    ):
        self.ledger_dir = Path(ledger_dir)
        self.orca_root = Path(orca_root) if orca_root is not None else None
        self.token_cap = int(token_cap)
        self.verify_with_rust = bool(verify_with_rust)
        orca_money = self._orca_active()
        # Single authority rule: if Orca manages money/credit, do not duplicate cost_cap_usd in token ledger.
        self.ledger = BudgetLedger(
            self.ledger_dir,
            token_cap=self.token_cap,
            step_cap=step_cap,
            cost_capped=(cost_cap_usd is not None and not orca_money),
            cost_cap_usd=(None if orca_money else cost_cap_usd),
            require_cost=(require_known_cost and not orca_money),
        )
        self.recovered = self.ledger.recover()
        if pools:
            self.ledger.configure_pools(pools)
        self._max_concurrency = max_concurrency
        self._slots_lock = threading.Lock()
        self._active_slots: set[str] = set()
        self._orca_holds: dict[str, str] = {}  # call_id -> fingerprint

    def _orca_active(self) -> bool:
        return self.orca_root is not None and spend_account._active(self.orca_root)

    def _acquire_slot(self, call_id: str) -> bool:
        if self._max_concurrency is None:
            return True
        with self._slots_lock:
            if call_id in self._active_slots:
                return True
            if len(self._active_slots) >= self._max_concurrency:
                return False
            self._active_slots.add(call_id)
            return True

    def _release_slot(self, call_id: str) -> None:
        if self._max_concurrency is None:
            return
        with self._slots_lock:
            self._active_slots.discard(call_id)

    def configure_pools(self, pools: dict[str, dict]) -> dict:
        return self.ledger.configure_pools(pools)

    def acquire_member_lease(self, member_id: str, max_tokens: int, *, max_steps: int | None = None,
                             pool: str = "execution", max_cost_usd: float | None = None) -> dict:
        return self.ledger.create_member_lease(
            member_id, max_tokens, max_steps=max_steps, pool=pool, max_cost_usd=max_cost_usd
        )

    def release_member_lease(self, member_id: str) -> bool:
        return self.ledger.release_member_lease(member_id)

    def _write_waiting_receipt(self, call_id: str, fingerprint: str) -> None:
        if self.orca_root is None:
            return
        rdir = self.orca_root / "resource-receipts"
        rdir.mkdir(parents=True, exist_ok=True)
        path = rdir / (call_id + ".json")
        path.write_text(json.dumps({"state": "resource_waiting", "invocation": call_id, "fingerprint": fingerprint}))

    def _mark_receipt_dispatched(self, call_id: str, fingerprint: str) -> None:
        if self.orca_root is None:
            return
        path = self.orca_root / "resource-receipts" / (call_id + ".json")
        if path.exists():
            path.write_text(json.dumps({"state": "in_flight", "invocation": call_id, "fingerprint": fingerprint}))

    def reserve(self, req: ReserveRequest) -> dict:
        call_id = req.call_id or uuid.uuid4().hex
        if not self._acquire_slot(call_id):
            action = "pause" if req.allow_pause else "reject"
            return {"ok": False, "action": action, "reason": "concurrency_slots_full",
                    "callId": call_id, "activeSlots": len(self._active_slots),
                    "maxConcurrency": self._max_concurrency}
        snap_before = self.ledger.snapshot() if self.verify_with_rust else None
        if self.verify_with_rust and snap_before is not None:
            v = rust_spend_verify(self.token_cap, snap_before["activeReserved"], snap_before["spent"], req.tokens)
            if v is not None and not v.get("accepted"):
                self._release_slot(call_id)
                return self._insufficient_decision(req, {"reason": "rust_kernel_budget_exhausted"})
        ok, info = self.ledger.reserve(
            req.tokens, self.token_cap, invocation=call_id, request_hash=req.request_hash,
            pool=req.pool, member_id=req.member_id, goal_id=req.goal_id, phase=req.phase,
            max_cost_usd=None if self._orca_active() else req.max_cost_usd,
        )
        if not ok:
            self._release_slot(call_id)
            return self._insufficient_decision(req, info)
        money_hold = None
        if self._orca_active() and req.binding is not None and req.source is not None:
            fp = req.request_hash or hashlib.sha256(call_id.encode()).hexdigest()
            self._write_waiting_receipt(call_id, fp)
            hold, err = spend_account.reserve(
                self.orca_root, req.binding, req.source, call_id, fp, req.orca_scope
            )
            if err is not None:
                # Orca money gate rejected -> safely release the unsent token reservation.
                self.ledger.cancel_unsent(info["leaseId"], reason=f"orca_{err}")
                self._release_slot(call_id)
                reason = "cost_upper_bound_unavailable" if err == "budget_unpriced" else err
                return {"ok": False, "action": "reject", "reason": reason, "callId": call_id}
            money_hold = hold
            self._orca_holds[call_id] = fp
        return {
            "ok": True, "action": "allow", "callId": call_id, "leaseId": info["leaseId"],
            "tokenReserved": info["reservedTokens"], "pool": info["pool"],
            "memberId": info["memberId"], "phase": info["phase"], "moneyHold": money_hold,
        }

    def _insufficient_decision(self, req: ReserveRequest, info: dict) -> dict:
        reason = info.get("reason", "budget_exhausted")
        shortage_reasons = {
            "pre_call_token_reservation_exceeds_budget", "pool_protected_budget_exhausted",
            "pool_token_budget_exhausted", "member_lease_token_exhausted", "rust_kernel_budget_exhausted",
        }
        if reason in shortage_reasons:
            snap = self.ledger.snapshot()
            avail = int(info.get("availableTokens", snap["remainingTokens"] or 0))
            if req.member_id and req.member_id in snap["memberLeases"]:
                avail = min(avail, int(snap["memberLeases"][req.member_id]["remainingTokens"]))
            if req.allow_degrade and req.min_tokens is not None and 0 < req.min_tokens <= avail:
                return {"ok": False, "action": "degrade", "reason": reason, "callId": req.call_id,
                        "suggestedTokens": avail, "requestedTokens": req.tokens, **info}
            if req.allow_pause and (snap["activeReserved"] > 0 or snap["pendingTokens"] > 0):
                return {"ok": False, "action": "pause", "reason": reason, "callId": req.call_id,
                        "availableTokens": avail, **info}
        return {"ok": False, "action": "reject", "reason": reason, "callId": req.call_id, **info}

    def mark_dispatched(self, call_id: str) -> dict:
        res = self.ledger.mark_dispatched(call_id)
        # Only the unique winner may advance the Orca receipt. Losers must not rewrite it.
        if res.get("ok") is True:
            fp = self._orca_holds.get(call_id)
            if fp:
                self._mark_receipt_dispatched(call_id, fp)
        return res

    def mark_sending(self, call_id: str) -> dict:
        return self.mark_dispatched(call_id)

    def cancel(self, call_id: str, *, reason: str = "unsent_abort") -> dict:
        res = self.ledger.cancel_unsent(call_id, reason=reason)
        if res.get("cancelled"):
            fp = self._orca_holds.pop(call_id, None)
            if fp and self._orca_active():
                try:
                    spend_account.withdraw_unsent(self.orca_root, call_id, fp)
                    res["moneyReleased"] = True
                except spend_account.BudgetError as exc:
                    res["moneyReleaseError"] = str(exc)
            self._release_slot(call_id)
        return res

    def mark_unknown(self, call_id: str, *, reason: str = "outcome_unknown") -> dict:
        res = self.ledger.mark_unknown(call_id, reason=reason)
        self._release_slot(call_id)
        return res

    def settle(
        self,
        call_id: str,
        *,
        usage: dict | None,
        forwarded_ok: bool = True,
        receipt_id: str | None = None,
        payload_hash: str | None = None,
        cost_usd: float | None = None,
        actual_micros: int | None = None,
        evidence_sha256: str | None = None,
        phase: str | None = None,
        wait_ms: int | None = None,
    ) -> dict:
        res = self.ledger.settle(
            call_id, usage, forwarded_ok, receipt_id=receipt_id,
            cost=cost_usd, payload_hash=payload_hash, phase=phase, wait_ms=wait_ms,
        )
        if self._orca_active() and actual_micros is not None and evidence_sha256 is not None:
            try:
                res["moneySummary"] = spend_account.settle(
                    self.orca_root, call_id, actual_micros, evidence_sha256
                )
                self._orca_holds.pop(call_id, None)
            except spend_account.BudgetError as exc:
                res["moneySettleError"] = str(exc)
        self._release_slot(call_id)
        return res

    def reconcile(
        self,
        call_id: str,
        *,
        usage: dict | None = None,
        receipt_id: str | None = None,
        payload_hash: str | None = None,
        cost_usd: float | None = None,
        actual_micros: int | None = None,
        evidence_sha256: str | None = None,
        resolved_by: str = "operator",
        release_unused: bool = False,
    ) -> dict:
        res = self.ledger.reconcile(
            call_id, usage=usage, cost=cost_usd, receipt_id=receipt_id,
            payload_hash=payload_hash, resolved_by=resolved_by, release_unused=release_unused,
        )
        if self._orca_active() and actual_micros is not None and evidence_sha256 is not None:
            try:
                res["moneySummary"] = spend_account.settle(
                    self.orca_root, call_id, actual_micros, evidence_sha256
                )
                self._orca_holds.pop(call_id, None)
            except spend_account.BudgetError as exc:
                res["moneySettleError"] = str(exc)
        self._release_slot(call_id)
        return res

    def record_lifecycle(self, goal_id: str, phase: str, *, tokens: int = 0, cost_usd: float | None = None,
                         wait_ms: int = 0, call_id: str | None = None, note: str | None = None) -> dict:
        return self.ledger.record_lifecycle_event(
            goal_id, phase, tokens=tokens, cost_usd=cost_usd, wait_ms=wait_ms, invocation=call_id, note=note
        )

    def query(self, *, goal_id: str | None = None, member_id: str | None = None, call_id: str | None = None) -> dict:
        snap = self.ledger.snapshot()
        out: dict[str, Any] = {
            "balance": snap["remainingTokens"],
            "reserved": snap["activeReserved"],
            "settled": snap["verifiedTokens"],
            "spent": snap["spent"],
            "pendingReconcile": snap["pendingCalls"],
            "pendingTokens": snap["pendingTokens"],
            "conflicts": snap["conflicts"],
            "knownCostUsd": snap["knownCostUsd"],
            "costUnknownCalls": snap["costUnknownCalls"],
            "costKnown": snap["costUnknownCalls"] == 0 and snap["knownCostUsd"] is not None,
            "pools": snap["pools"],
            "memberLeases": snap["memberLeases"],
            "concurrency": {
                "max": self._max_concurrency,
                "active": len(self._active_slots),
            },
            "money": spend_account.status(self.orca_root) if self._orca_active() else {"enabled": False},
            "lifecycle": self.ledger.lifecycle_summary(goal_id),
            "dbOps": self.ledger._db_ops,
        }
        if member_id is not None:
            out["memberLease"] = snap["memberLeases"].get(member_id)
        if call_id is not None:
            out["call"] = self.ledger.lookup(call_id)
        return out

    def close(self) -> None:
        self.ledger.close()


def build_port(*, root, deps):
    from orca.batch2_b_port import build_port as _build
    return _build(root=root, deps=deps)
