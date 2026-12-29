"""Host-side control for upstream mini-swe-agent 3.1.0: D authority + budget gate, unified D receipts,
atomic per-step checkpoints, cross-process resume, and independent acceptance binding.

The upstream DefaultAgent loop is not modified; this module only wraps the Model protocol, supplies a
bwrap Environment, and (for resume) continues the upstream step loop from saved messages.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
for p in (str(BACKEND), str(BACKEND / "stage_e"), str(BACKEND / "orca")):
    if p not in sys.path:
        sys.path.insert(0, p)

from stage_e import d_receipts  # noqa: E402
from stage_e.evidence_progress import candidate_revision  # noqa: E402



def atomic_write_json(path: Path, data) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class HostControl:
    """Per-action gate + receipts + checkpoint state. Lives on the host; never exposed to the sandbox."""

    def __init__(self, run_dir: str | Path, *, e_goal_id: str, d_goal_id: str | None = None,
                 d_config: str | None = None, max_total_tokens: int = 300_000, max_steps: int = 18,
                 route: dict | None = None, pause_after_calls: int = 0):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.e_goal_id, self.d_goal_id, self.d_config = e_goal_id, d_goal_id, d_config
        self.max_total_tokens, self.max_steps = int(max_total_tokens), int(max_steps)
        self.pause_after_calls = int(pause_after_calls or 0)
        self.session_calls_at_start: int | None = None
        self.route = route or {"id": "openai-next-miniswe", "model": "deepseek-v4.1-flash-1214",
                               "funding": "user_authorized_test"}
        self.spans_db = self.run_dir / "genai-spans.sqlite3"
        self.state_path = self.run_dir / "adapter-state.json"
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        return {"modelCalls": 0, "sandboxActions": 0, "promptTokens": 0, "completionTokens": 0, "totalTokens": 0,
                "tokensUnknownCalls": 0, "stops": [], "sessions": [], "cost": "unknown"}

    def save_state(self) -> None:
        atomic_write_json(self.state_path, self.state)

    def usage(self) -> dict:
        s = self.state
        return {"modelCalls": s["modelCalls"], "promptTokens": s["promptTokens"],
                "completionTokens": s["completionTokens"], "totalTokens": s["totalTokens"],
                "tokensUnknownCalls": s["tokensUnknownCalls"], "cost": "unknown"}

    def gate(self, action: str, detail: dict | None = None) -> dict:
        seq = self.state["modelCalls"] + self.state["sandboxActions"] + 1
        iid = d_receipts.new_invocation_id(self.e_goal_id, "miniswe-" + action, seq)
        auth = d_receipts.authorize_invocation(
            self.run_dir, iid, d_goal_id=self.d_goal_id, config_path=self.d_config, e_goal_id=self.e_goal_id,
            action="model_call" if action == "model_call" else "sandbox_run", route=self.route,
            d_db_path=self.spans_db, kind="miniswe_" + action)
        allowed, reason = bool(auth["allowed"]), auth.get("reason")
        if allowed and auth.get("control") == "revised":
            allowed, reason = False, "d_authority_revised_requires_host_review"
        if allowed and action == "model_call" and self.pause_after_calls:
            if self.session_calls_at_start is None:
                self.session_calls_at_start = self.state["modelCalls"]
            if self.state["modelCalls"] - self.session_calls_at_start >= self.pause_after_calls:
                allowed, reason = False, f"host_pause_after_calls:{self.pause_after_calls}"
        if allowed and action == "model_call" and self.state.get("costUnknownCalls")                 and (self.state.get("requireKnownCost") or self.state.get("costCapUsd") is not None):
            allowed, reason = False, "unknown_cost_fail_closed"
        if allowed and action == "model_call":
            if self.state["modelCalls"] >= self.max_steps:
                allowed, reason = False, f"step_budget_exhausted:{self.state['modelCalls']}/{self.max_steps}"
            elif self.state["totalTokens"] >= self.max_total_tokens:
                allowed, reason = False, f"total_token_budget_exhausted:{self.state['totalTokens']}/{self.max_total_tokens}"
            elif self.state["tokensUnknownCalls"]:
                allowed, reason = False, "token_usage_unknown_budget_unverifiable"
        decision = {"allowed": allowed, "reason": reason, "control": auth.get("control"), "invocationId": iid,
                    "action": action, "usage": self.usage(), "detail": detail or {}}
        if not allowed:
            self.state["stops"].append({k: decision[k] for k in ("action", "reason", "control", "invocationId")}
                                       | {"at": int(time.time()), "usage": self.usage()})
            self.save_state()
        return decision

    def record_model_call(self, invocation_id: str, usage: dict | None, latency_ms: int, outcome: str = "ok") -> None:
        usage = usage or {}
        s = self.state
        s["modelCalls"] += 1
        if usage.get("total_tokens") is None:
            s["tokensUnknownCalls"] += 1
        else:
            s["promptTokens"] += int(usage.get("prompt_tokens") or 0)
            s["completionTokens"] += int(usage.get("completion_tokens") or 0)
            s["totalTokens"] += int(usage.get("total_tokens") or 0)
        d_receipts.record_unified_receipt(
            self.run_dir, invocation_id, d_goal_id=self.d_goal_id, e_goal_id=self.e_goal_id, plan_revision=None,
            route=self.route, res={"usage": usage}, latency_ms=latency_ms, outcome=outcome, kind="miniswe_model_call",
            cost_usd=None, d_db_path=self.spans_db)
        self.save_state()

    def record_rejected_call(self, invocation_id: str, latency_ms: int) -> None:
        """Proxy refused before forwarding (403 host budget gate): not a model call, cost stays unknown."""
        d_receipts.record_unified_receipt(
            self.run_dir, invocation_id, d_goal_id=self.d_goal_id, e_goal_id=self.e_goal_id, plan_revision=None,
            route=self.route, res={"usage": {}}, latency_ms=latency_ms, outcome="rejected", kind="miniswe_model_call",
            cost_usd=None, d_db_path=self.spans_db)
        self.save_state()

    def record_action(self, info: dict) -> None:
        s = self.state
        s["sandboxActions"] += 1
        iid = d_receipts.new_invocation_id(self.e_goal_id, "miniswe-sandbox_done", s["sandboxActions"])
        d_receipts.record_unified_receipt(
            self.run_dir, iid, d_goal_id=self.d_goal_id, e_goal_id=self.e_goal_id, plan_revision=None,
            route=self.route, res={"usage": {}}, outcome="ok" if info.get("returncode") == 0 else "error",
            kind="miniswe_sandbox_run", cost_usd=None, d_db_path=self.spans_db)
        with open(self.run_dir / "sandbox-actions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({**info, "invocationId": iid, "at": int(time.time())}, ensure_ascii=False) + "\n")
        self.save_state()


class GatedModel:
    """Model protocol wrapper: gate before every model call, record usage + receipt after."""

    def __init__(self, inner, control: HostControl):
        self.inner, self.control = inner, control
        self.config = inner.config
        self.pending_invocation: str | None = None

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def query(self, messages, **kwargs):
        d = self.control.gate("model_call")
        if not d["allowed"]:
            from miniswe_adapter.sandbox_env import GateStopped
            raise GateStopped({"role": "exit", "content": "GateStopped",
                               "extra": {"exit_status": "GateStopped", "submission": "", "gate": d}})
        t0 = time.monotonic()
        try:
            msg = self.inner.query(messages, **kwargs)
        except Exception as e:
            if _budget_rejected(e):
                self.control.record_rejected_call(d["invocationId"], int((time.monotonic() - t0) * 1000))
                raise
            usage = _usage_from_format_error(e)
            self.control.record_model_call(d["invocationId"], usage, int((time.monotonic() - t0) * 1000),
                                           outcome="error" if usage is None else "format_error")
            raise
        resp = (msg.get("extra") or {}).get("response") or {}
        self.control.record_model_call(d["invocationId"], resp.get("usage"), int((time.monotonic() - t0) * 1000))
        msg.setdefault("extra", {})["invocationId"] = d["invocationId"]
        return msg


def _usage_from_format_error(e) -> dict | None:
    for m in getattr(e, "messages", ()) or ():
        resp = (m.get("extra") or {}).get("response")
        if isinstance(resp, dict) and resp.get("usage"):
            return resp["usage"]
    return None


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _budget_rejected(e) -> bool:
    text = str(e)
    return "host_budget_gate" in text or "pre_call_token_reservation_exceeds_budget" in text or (
        "unknown_cost_fail_closed" in text)
