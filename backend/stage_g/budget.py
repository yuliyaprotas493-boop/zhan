"""Stage G unified budget: ONE ledger for planner, worker seats, reviewer and reorganization calls.

The shared BudgetProxy (miniswe_adapter) owns the durable SQLite ledger in <org_dir>/budget and injects the
real key in memory only. Worker seats run their own adapter proxy whose upstream is this shared proxy, so
every seat call is reserved and settled against the same org-wide token cap before it reaches the provider.
Step caps are enforced here across all roles. Unknown cost is recorded as null, never 0.
"""
from __future__ import annotations

import json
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

from miniswe_adapter.budget_proxy import PLACEHOLDER_KEY, BudgetProxy  # noqa: E402

from .registry import API_BASE, KEY_ENV, model_family  # noqa: E402
import os  # noqa: E402


class _Control:
    """Minimal control object for the reused BudgetProxy (goal_web's interpreter has no minisweagent,
    which HostControl imports). The durable ledger itself is the reused BudgetLedger inside BudgetProxy."""

    def __init__(self, run_dir: Path, max_total_tokens: int):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.max_total_tokens = int(max_total_tokens)
        self.state_path = self.run_dir / "stage-g-proxy-state.json"
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {"totalTokens": 0, "proxyEvents": []}

    def save_state(self) -> None:
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)


class UnifiedBudget:
    def __init__(self, org_dir: Path, *, max_total_tokens: int, max_steps: int, upstream: str = API_BASE,
                 key_env: str = KEY_ENV):
        self.org_dir = Path(org_dir)
        self.dir = self.org_dir / "budget"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_total_tokens, self.max_steps = int(max_total_tokens), int(max_steps)
        self.control = _Control(self.dir, self.max_total_tokens)
        self.proxy = BudgetProxy(self.control, upstream, lambda: os.environ.get(key_env, ""),
                                 max_tokens_default=4096, step_cap=self.max_steps).start()
        limits = self.ledger()
        self.max_total_tokens = self.control.max_total_tokens = limits["maxTotalTokens"]
        self.max_steps = limits["maxSteps"]
        self.calls_path = self.org_dir / "model-calls.jsonl"
        self.lock = threading.Lock()
        self._recorded = set()
        self.steps_used = self._count_steps()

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

    def ledger(self) -> dict:
        return self.proxy.ledger.snapshot()

    def remaining_tokens(self) -> int:
        s = self.ledger()
        return max(0, self.max_total_tokens - int(s["spent"]) - int(s["activeReserved"]))

    def set_seat_cap(self, seat_tokens: int) -> None:
        """Temporarily bound the shared proxy so one seat cannot burn another seat's or reorg's budget."""
        spent = int(self.ledger()["spent"])
        self.control.max_total_tokens = min(self.max_total_tokens, spent + max(1, int(seat_tokens)))

    def clear_seat_cap(self) -> None:
        self.control.max_total_tokens = self.max_total_tokens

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
            # Codex CLI seats have no adapter state: attribute shared-proxy events not yet imported.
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
            rec = {"role": role, "seatId": seat_id, "model": model, "modelFamily": model_family(model),
                   "forwarded": ev.get("kind") == "forwarded", "httpStatus": ev.get("status"),
                   "totalTokens": ev.get("totalTokens"), "chargedTokens": ev.get("chargedTokens"),
                   "settlement": ev.get("settlement"), "cost_usd": None, "costBasis": "unknown",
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
            rec = {"role": role, "seatId": seat_id, "model": model, "modelFamily": model_family(model),
                   "forwarded": ev.get("kind") == "forwarded", "httpStatus": ev.get("status"),
                   "totalTokens": ev.get("totalTokens"), "chargedTokens": ev.get("chargedTokens"),
                   "settlement": ev.get("settlement"), "cost_usd": None, "costBasis": "unknown",
                   "wallMs": None, "at": ev.get("at"), "via": "shared-proxy"}
            rec["invocation"] = ev.get("invocation")
            rec["receiptId"] = ev.get("receiptId")
            if self._record(rec):
                out.append(rec)
        self.control.state["_stageGImported"] = len(events)
        self.control.save_state()
        return out

    def chat(self, role: str, model: str, messages: list[dict], *, max_tokens: int = 2048,
             seat_id: str | None = None, json_mode: bool = True, invocation: str | None = None) -> dict:
        """Host-side model call (planner / reviewer / reorganization) through the shared proxy."""
        if invocation is None:
            invocation = uuid.uuid4().hex
        if self.remaining_steps() <= 0:
            rec = {"role": role, "invocation": invocation, "seatId": seat_id, "model": model, "forwarded": False,
                   "blockedReason": f"step_budget_exhausted:{self.steps_used}/{self.max_steps}", "cost_usd": None}
            self._record(rec)
            return {"ok": False, "error": rec["blockedReason"], "receipt": rec}
        body = {"model": model, "messages": messages, "max_tokens": int(max_tokens)}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if model_family(model) == "deepseek":
            body["thinking"] = {"type": "disabled"}
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     method="POST", headers={"Content-Type": "application/json",
                                                             "Authorization": "Bearer " + PLACEHOLDER_KEY,
                                                             "X-Budget-Invocation": invocation,
                                                             "User-Agent": "curl/8.5.0"})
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
        usage = doc.get("usage") if isinstance(doc, dict) and status == 200 else None
        usage = usage if isinstance(usage, dict) else {}
        content = None
        try:
            content = doc["choices"][0]["message"].get("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            pass
        error = doc.get("error") if isinstance(doc, dict) else None
        blocked = status == 403 and isinstance(error, dict) and error.get("type") == "host_budget_gate"
        rec = {"role": role, "seatId": seat_id, "model": model, "modelFamily": model_family(model),
               "forwarded": not blocked, "httpStatus": status,
               "promptTokens": usage.get("prompt_tokens"), "completionTokens": usage.get("completion_tokens"),
               "totalTokens": usage.get("total_tokens"), "cost_usd": None, "costBasis": "unknown",
               "wallMs": wall, "at": round(time.time(), 3), "via": "shared-proxy"}
        rec["invocation"] = invocation
        if blocked:
            rec["blockedReason"] = error.get("reason", "host_budget_gate")
        else:
            entry = self.proxy.ledger.lookup(invocation)
            if entry:
                rec.update(leaseId=entry["lease_id"], receiptId=entry["receipt"], chargedTokens=entry["charged"],
                           totalTokens=entry["charged"] if entry["receipt"] else None)
        self._record(rec)
        self.control.state["_stageGImported"] = len(self.control.state.get("proxyEvents", []))
        self.control.save_state()
        ok = status == 200 and isinstance(content, str)
        err = None if ok else f"http_{status}:" + raw.decode("utf-8", "replace")[:300]
        return {"ok": ok, "content": content, "error": err, "receipt": rec,
                "responseModel": doc.get("model") if isinstance(doc, dict) else None}

    def summary(self) -> dict:
        calls = []
        if self.calls_path.exists():
            calls = [json.loads(x) for x in self.calls_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        # Log rows are observations. Prefer the durable settlement after late reconciliation.
        entries = self.proxy.ledger.entries()
        for call in calls:
            if call.get("forwarded") and call.get("invocation"):
                entry = entries.get(call["invocation"])
                if entry:
                    if entry["receipt"]:
                        call["settlement"] = "actual_usage"
                    call.update(leaseId=entry["lease_id"], receiptId=entry["receipt"], chargedTokens=entry["charged"],
                                totalTokens=entry["charged"] if entry["receipt"] else None)
        led = self.ledger()
        by_role: dict[str, dict] = {}
        for c in calls:
            b = by_role.setdefault(c["role"], {"calls": 0, "forwarded": 0, "totalTokens": 0, "unknownUsage": 0})
            b["calls"] += 1
            if c.get("forwarded"):
                b["forwarded"] += 1
            if isinstance(c.get("totalTokens"), int):
                b["totalTokens"] += c["totalTokens"]
            elif c.get("forwarded"):
                b["unknownUsage"] += 1
        # Legacy rows without an invocation may carry a hold absent from the shared ledger.
        # Linked rows above always use the latest durable settlement.
        charged_unknown = 0
        unknown_calls = 0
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
        return {"maxTotalTokens": self.max_total_tokens, "maxSteps": self.max_steps,
                "ledgerSpentTokens": spent, "ledgerPromptTokens": led["prompt"],
                "ledgerCompletionTokens": led["completion"],
                "ledgerUnknownUsageCalls": max(int(led["unknownUsage"]), unknown_calls),
                "stepsUsed": max(self.steps_used, led["calls"]),
                "verifiedTokens": led["verifiedTokens"], "pendingTokens": led["pendingTokens"],
                "receiptConflicts": led["conflicts"], "remainingTokens": self.remaining_tokens(),
                "remainingSteps": self.remaining_steps(), "byRole": by_role,
                "hostPromptTokensKnown": prompt, "hostCompletionTokensKnown": completion,
                "cost_usd": None, "costBasis": "unknown",
                "costNote": "provider returned no price; unknown cost is null, never 0",
                "calls": calls}
