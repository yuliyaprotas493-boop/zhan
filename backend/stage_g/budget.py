"""Stage G unified budget: ONE ledger for planner, parallel worker seats, reviewer and rework calls.

Each parallel member gets an independent SQLite-backed MemberLease (no shared mutable seat_cap interference).
Construction (execution), independent review (review), and bounded rework (rework) pools are isolated and
protected. Unknown cost is always recorded as null (None), never 0.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from miniswe_adapter.budget_proxy import PLACEHOLDER_KEY
from performance.lifecycle import LifecycleProxy as BudgetProxy, require_clear  # noqa: E402

from .registry import API_BASE, KEY_ENV, model_family  # noqa: E402


class _Control:
    """Minimal control object for the reused BudgetProxy. Thread-local seat cap avoids cross-member interference."""

    def __init__(self, run_dir: Path, max_total_tokens: int):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._global_max_total_tokens = int(max_total_tokens)
        self._scoped = threading.local()
        self.state_path = self.run_dir / "stage-g-proxy-state.json"
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {"totalTokens": 0, "proxyEvents": []}

    @property
    def max_total_tokens(self) -> int:
        scoped = getattr(self._scoped, "cap", None)
        return self._global_max_total_tokens if scoped is None else min(self._global_max_total_tokens, scoped)

    @max_total_tokens.setter
    def max_total_tokens(self, value: int) -> None:
        self._global_max_total_tokens = int(value)

    def set_thread_cap(self, cap: int | None) -> None:
        self._scoped.cap = int(cap) if cap is not None else None

    def save_state(self) -> None:
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)


class MemberLease:
    """Independent per-member resource lease backed by BudgetLedger (safe for parallel members)."""

    def __init__(self, budget: UnifiedBudget, member_id: str, pool: str, max_tokens: int,
                 max_steps: int | None = None, max_cost_usd: float | None = None, lease_key: str = ""):
        self.budget = budget
        self.member_id = member_id
        self.pool = pool
        self.max_tokens = int(max_tokens)
        self.max_steps = max_steps
        self.max_cost_usd = max_cost_usd
        self.lease_key = lease_key

    def headers(self, *, goal_id: str | None = None, phase: str = "attempt",
                max_cost_usd: float | None = None) -> dict[str, str]:
        hdrs = {"X-Budget-Pool": self.pool, "X-Budget-Member": self.member_id, "X-Budget-Phase": phase}
        if goal_id:
            hdrs["X-Budget-Goal"] = goal_id
        if max_cost_usd is not None:
            hdrs["X-Budget-Max-Cost"] = str(max_cost_usd)
        return hdrs

    def chat(self, role: str, model: str, messages: list[dict], *, max_tokens: int = 2048,
             json_mode: bool = True, invocation: str | None = None, goal_id: str | None = None,
             phase: str = "attempt", max_cost_usd: float | None = None) -> dict:
        return self.budget.chat(
            role, model, messages, max_tokens=max_tokens, seat_id=self.member_id,
            json_mode=json_mode, invocation=invocation, pool=self.pool,
            member_id=self.member_id, goal_id=goal_id, phase=phase, max_cost_usd=max_cost_usd,
        )

    def remaining_tokens(self) -> int:
        info = self.budget.ledger().get("memberLeases", {}).get(self.member_id)
        return int(info["remainingTokens"]) if info else 0

    def release(self) -> bool:
        return self.budget.release_member_lease(self.member_id)

    def __enter__(self) -> MemberLease:
        return self

    def __exit__(self, *args) -> None:
        self.release()


class UnifiedBudget:
    def __init__(self, org_dir: Path, *, max_total_tokens: int, max_steps: int, upstream: str = API_BASE,
                 key_env: str = KEY_ENV, cost_cap_usd: float | None = None, pools: dict[str, dict] | None = None):
        self.org_dir = Path(org_dir)
        self.dir = self.org_dir / "budget"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_total_tokens, self.max_steps = int(max_total_tokens), int(max_steps)
        self.control = _Control(self.dir, self.max_total_tokens)
        self.proxy = BudgetProxy(
            self.control, upstream, lambda: os.environ.get(key_env, ""),
            max_tokens_default=4096, step_cap=self.max_steps, cost_cap_usd=cost_cap_usd,
        ).start()
        try:
            if pools:
                self.proxy.ledger.configure_pools(pools)
            limits = self.ledger()
            self.max_total_tokens = self.control.max_total_tokens = limits["maxTotalTokens"]
            self.max_steps = limits["maxSteps"]
            self.calls_path = self.org_dir / "model-calls.jsonl"
            self.lock = threading.Lock()
            self._recorded = set()
            self.steps_used = self._count_steps()
        except BaseException:
            self.proxy.stop()
            raise

    def _count_steps(self) -> int:
        if not self.calls_path.exists():
            return 0
        count = 0
        for line in self.calls_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            key = rec.get("invocation")
            if rec.get("forwarded") and (not key or key not in self._recorded):
                count += 1
                if key:
                    self._recorded.add(key)
        return count

    @property
    def base_url(self) -> str:
        return self.proxy.base_url

    def close(self) -> None:
        self.proxy.stop()

    def verify_closed(self, summary: dict) -> None:
        require_clear(self.proxy, summary)

    def ledger(self) -> dict:
        return self.proxy.ledger.snapshot()

    def configure_pools(self, pools: dict[str, dict]) -> dict:
        return self.proxy.ledger.configure_pools(pools)

    def acquire_member_lease(self, member_id: str, max_tokens: int, *, max_steps: int | None = None,
                             pool: str = "execution", max_cost_usd: float | None = None) -> MemberLease:
        info = self.proxy.ledger.create_member_lease(
            member_id, max_tokens, max_steps=max_steps, pool=pool, max_cost_usd=max_cost_usd
        )
        return MemberLease(self, member_id, pool, max_tokens, max_steps, max_cost_usd, info["leaseKey"])

    def release_member_lease(self, member_id: str) -> bool:
        return self.proxy.ledger.release_member_lease(member_id)

    def cancel_unsent(self, key: str, *, reason: str = "unsent_abort") -> dict:
        return self.proxy.ledger.cancel_unsent(key, reason=reason)

    def mark_unknown(self, key: str, *, reason: str = "outcome_unknown") -> dict:
        return self.proxy.ledger.mark_unknown(key, reason=reason)

    def reconcile(self, key: str, **kw) -> dict:
        return self.proxy.ledger.reconcile(key, **kw)

    def lifecycle_summary(self, goal_id: str | None = None) -> dict:
        return self.proxy.ledger.lifecycle_summary(goal_id)

    def remaining_tokens(self) -> int:
        s = self.ledger()
        return max(0, self.max_total_tokens - int(s["spent"]) - int(s["activeReserved"]))

    def set_seat_cap(self, seat_tokens: int) -> None:
        """Legacy thread-local cap wrapper. New parallel callers should use acquire_member_lease()."""
        spent = int(self.ledger()["spent"])
        self.control.set_thread_cap(min(self.max_total_tokens, spent + max(1, int(seat_tokens))))

    def clear_seat_cap(self) -> None:
        self.control.set_thread_cap(None)

    def remaining_steps(self) -> int:
        return max(0, self.max_steps - max(self.steps_used, self.ledger()["calls"]))

    def _record(self, rec: dict) -> bool:
        with self.lock:
            key = rec.get("invocation")
            if key and rec.get("forwarded") and key in self._recorded:
                return False
            with open(self.calls_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if rec.get("forwarded"):
                self.steps_used += 1
                if key:
                    self._recorded.add(key)
            return True

    def record_seat_calls(self, seat_id: str, role: str, seat_run_dir: Path, model: str) -> list[dict]:
        """Import a seat adapter's proxy events into the unified call log (steps counted once)."""
        st = Path(seat_run_dir) / "adapter-state.json"
        if not st.exists():
            return self._import_shared_events(seat_id, role, model)
        state = json.loads(st.read_text(encoding="utf-8"))
        seen = state.get("_stageGImported", 0)
        events = state.get("proxyEvents", [])
        out = []
        for index, ev in enumerate(events):
            if index < seen and (not ev.get("invocation") or ev.get("kind") != "forwarded" or ev.get("sharedGateBlocked")):
                continue
            if ev.get("kind") not in ("forwarded", "blocked_before_forward"):
                continue
            cost = ev.get("costUsd")
            rec = {"role": role, "seatId": seat_id, "model": model, "modelFamily": model_family(model),
                   "forwarded": ev.get("kind") == "forwarded", "httpStatus": ev.get("status"),
                   "totalTokens": ev.get("totalTokens"), "chargedTokens": ev.get("chargedTokens"),
                   "settlement": ev.get("settlement"), "cost_usd": cost,
                   "costBasis": "provider" if cost is not None else "unknown",
                   "wallMs": None, "at": ev.get("at"), "via": "seat-proxy->shared-proxy"}
            if ev.get("kind") == "blocked_before_forward":
                rec["blockedReason"] = ev.get("reason")
            if ev.get("sharedGateBlocked"):
                rec.update(forwarded=False, blockedReason="host_budget_gate", chargedTokens=None, settlement=None)
            rec["invocation"] = ev.get("invocation")
            rec["receiptId"] = ev.get("receiptId")
            if self._record(rec):
                out.append(rec)
        state["_stageGImported"] = len(events)
        st.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        self.control.state["_stageGImported"] = len(self.control.state.get("proxyEvents", []))
        self.control.save_state()
        return out

    def _import_shared_events(self, seat_id: str, role: str, model: str) -> list[dict]:
        events = self.control.state.get("proxyEvents", [])
        start = int(self.control.state.get("_stageGImported", 0))
        out = []
        for index, ev in enumerate(events):
            if index < start and (not ev.get("invocation") or ev.get("kind") != "forwarded"):
                continue
            if ev.get("kind") not in ("forwarded", "blocked_before_forward"):
                continue
            cost = ev.get("costUsd")
            rec = {"role": role, "seatId": seat_id, "model": model, "modelFamily": model_family(model),
                   "forwarded": ev.get("kind") == "forwarded", "httpStatus": ev.get("status"),
                   "totalTokens": ev.get("totalTokens"), "chargedTokens": ev.get("chargedTokens"),
                   "settlement": ev.get("settlement"), "cost_usd": cost,
                   "costBasis": "provider" if cost is not None else "unknown",
                   "wallMs": None, "at": ev.get("at"), "via": "shared-proxy"}
            rec["invocation"] = ev.get("invocation")
            rec["receiptId"] = ev.get("receiptId")
            if self._record(rec):
                out.append(rec)
        self.control.state["_stageGImported"] = len(events)
        self.control.save_state()
        return out

    def chat(self, role: str, model: str, messages: list[dict], *, max_tokens: int = 2048,
             seat_id: str | None = None, json_mode: bool = True, invocation: str | None = None,
             pool: str | None = None, member_id: str | None = None, goal_id: str | None = None,
             phase: str | None = None, max_cost_usd: float | None = None) -> dict:
        """Host-side model call (planner / reviewer / worker / rework) through the shared proxy."""
        if invocation is None:
            invocation = uuid.uuid4().hex
        if self.remaining_steps() <= 0:
            rec = {"role": role, "invocation": invocation, "seatId": seat_id, "model": model, "forwarded": False,
                   "blockedReason": f"step_budget_exhausted:{self.steps_used}/{self.max_steps}", "cost_usd": None}
            self._record(rec)
            return {"ok": False, "error": rec["blockedReason"], "receipt": rec}
        eff_pool = pool or ("review" if role == "reviewer" else ("rework" if role == "rework" else "execution"))
        eff_phase = phase or ("plan" if role == "planner" else ("review" if role == "reviewer" else ("rework" if role == "rework" else "attempt")))
        body = {"model": model, "messages": messages, "max_tokens": int(max_tokens)}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if model_family(model) == "deepseek":
            body["thinking"] = {"type": "disabled"}
        headers = {
            "Content-Type": "application/json", "Authorization": "Bearer " + PLACEHOLDER_KEY,
            "X-Budget-Invocation": invocation, "X-Budget-Pool": eff_pool,
            "X-Budget-Phase": eff_phase, "User-Agent": "curl/8.5.0",
        }
        if member_id:
            headers["X-Budget-Member"] = member_id
        if goal_id:
            headers["X-Budget-Goal"] = goal_id
        if max_cost_usd is not None:
            headers["X-Budget-Max-Cost"] = str(max_cost_usd)
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     method="POST", headers=headers)
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except Exception as e:  # noqa: BLE001
            status, raw = 599, json.dumps({"error": type(e).__name__}).encode()
        wall = int((time.monotonic() - t0) * 1000)
        try:
            doc = json.loads(raw)
        except ValueError:
            doc = {}
        entry = self.proxy.ledger.lookup(invocation)
        usage = doc.get("usage") if isinstance(doc, dict) and isinstance(doc.get("usage"), dict) else {}
        blocked = status == 403 and isinstance(doc, dict) and isinstance(doc.get("error"), dict) and doc["error"].get("type") == "host_budget_gate"
        cost_usd = entry["cost"] if entry else None
        rec = {
            "role": role, "seatId": seat_id, "memberId": member_id, "pool": eff_pool, "phase": eff_phase,
            "invocation": invocation, "leaseId": entry["lease_id"] if entry else None, "receiptId": entry["receipt"] if entry else None,
            "model": model, "modelFamily": model_family(model), "forwarded": not blocked,
            "httpStatus": status, "promptTokens": usage.get("prompt_tokens"),
            "completionTokens": usage.get("completion_tokens"), "totalTokens": usage.get("total_tokens"),
            "chargedTokens": entry["charged"] if entry else None, "cost_usd": cost_usd,
            "costBasis": "provider" if cost_usd is not None else "unknown",
            "wallMs": wall, "at": round(time.time(), 3), "via": "shared-proxy",
        }
        if blocked:
            rec["blockedReason"] = doc["error"].get("message")
        self._record(rec)
        if status != 200 or not isinstance(doc, dict) or not doc.get("choices"):
            return {"ok": False, "error": f"http_{status}:{raw[:240].decode('utf-8', 'replace')}", "receipt": rec}
        msg = doc["choices"][0].get("message") or {}
        return {"ok": True, "responseModel": doc.get("model"), "content": msg.get("content") or "", "reasoning": msg.get("reasoning_content"),
                "receipt": rec, "raw": doc}

    def summary(self) -> dict:
        calls = []
        if self.calls_path.exists():
            calls = [json.loads(line) for line in self.calls_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        entries = self.proxy.ledger.entries()
        by_role: dict[str, dict] = {}
        for c in calls:
            row = entries.get(c.get("invocation"))
            if row:
                c["leaseId"] = row["lease_id"]
                c["receiptId"] = row["receipt"]
                c["chargedTokens"] = row["charged"]
                c["pending"] = bool(row["pending"])
                c["receiptConflict"] = row["conflict"]
                c["cost_usd"] = row["cost"]
                if row["receipt"]:
                    c["totalTokens"], c["promptTokens"], c["completionTokens"] = row["charged"], row["prompt"], row["completion"]
            role = by_role.setdefault(c["role"], {"calls": 0, "forwarded": 0, "totalTokens": 0, "unknownUsage": 0})
            role["calls"] += 1
            if c.get("forwarded"):
                role["forwarded"] += 1
                if isinstance(c.get("totalTokens"), int):
                    role["totalTokens"] += c["totalTokens"]
                else:
                    role["unknownUsage"] += 1
        led = self.ledger()
        charged_unknown, unknown_calls = 0, 0
        for c in calls:
            if not c.get("forwarded") or isinstance(c.get("totalTokens"), int):
                continue
            unknown_calls += 1
            if isinstance(c.get("chargedTokens"), int):
                charged_unknown += c["chargedTokens"]
                role = by_role.setdefault(c["role"], {"calls": 0, "forwarded": 0, "totalTokens": 0, "unknownUsage": 0})
                role["totalTokens"] += c["chargedTokens"]
        known = sum(c["totalTokens"] for c in calls if c.get("forwarded") and isinstance(c.get("totalTokens"), int))
        spent = max(int(led["spent"]), known + charged_unknown)
        prompt = sum(c.get("promptTokens") or 0 for c in calls if isinstance(c.get("promptTokens"), int))
        completion = sum(c.get("completionTokens") or 0 for c in calls if isinstance(c.get("completionTokens"), int))
        cost_known = led["costUnknownCalls"] == 0 and led["knownCostUsd"] is not None
        return {
            "maxTotalTokens": self.max_total_tokens, "maxSteps": self.max_steps,
            "ledgerSpentTokens": spent, "ledgerPromptTokens": led["prompt"],
            "ledgerCompletionTokens": led["completion"],
            "ledgerUnknownUsageCalls": max(int(led["unknownUsage"]), unknown_calls),
            "stepsUsed": max(self.steps_used, led["calls"]),
            "verifiedTokens": led["verifiedTokens"], "pendingTokens": led["pendingTokens"],
            "receiptConflicts": led["conflicts"], "remainingTokens": self.remaining_tokens(),
            "remainingSteps": self.remaining_steps(), "byRole": by_role,
            "pools": led["pools"], "memberLeases": led["memberLeases"],
            "lifecycle": self.lifecycle_summary(),
            "hostPromptTokensKnown": prompt, "hostCompletionTokensKnown": completion,
            "cost_usd": led["knownCostUsd"] if cost_known else None,
            "knownCostUsd": led["knownCostUsd"],
            "costUnknownCalls": led["costUnknownCalls"],
            "costBasis": "provider" if cost_known else "unknown",
            "costNote": "provider returned verified cost" if cost_known else "provider returned no price; unknown cost is null, never 0",
            "calls": calls,
        }
