"""Host-side in-memory credential proxy and pre-call budget reservation.

mini-swe-agent / litellm only ever see a non-secret placeholder and talk to this local proxy. The proxy
injects the real Authorization header on outbound requests, reserves estimated prompt tokens + max_tokens
against the remaining total-token budget BEFORE forwarding (fail closed), marks dispatch right before
sending, commits actual usage + payload hash afterwards, and applies fail-closed handling for unknown cost.
It never writes the secret to disk.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from miniswe_adapter.budget_ledger import BudgetLedger, usage_counts, valid_tokens

PLACEHOLDER_KEY = "proxy-managed-placeholder"
AUTH_HEADER_NAMES = {"authorization", "api-key", "x-api-key", "proxy-authorization"}
BUDGET_HEADERS = {
    "x-budget-invocation", "x-budget-pool", "x-budget-member",
    "x-budget-goal", "x-budget-phase", "x-budget-max-cost",
}


def estimate_prompt_tokens(body: dict) -> int:
    """Conservative upper bound: every UTF-8 byte of the full request body can be at most one token
    (byte-level BPE never emits more tokens than bytes), plus chat framing overhead per message."""
    msgs = body.get("messages") or body.get("input") or []
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    return len(raw) + 8 * (len(msgs) if isinstance(msgs, list) else 1) + 16


def extract_cost(resp: dict):
    for k in ("cost_usd", "cost"):
        v = resp.get(k)
        if type(v) in (int, float) and 0 <= v <= 1e308 and math.isfinite(v):
            return float(v)
    u = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
    for k in ("cost_usd", "cost"):
        v = u.get(k)
        if type(v) in (int, float) and 0 <= v <= 1e308 and math.isfinite(v):
            return float(v)
    return None


def _parse_max_cost(raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        v = float(raw)
        return v if math.isfinite(v) and 0.0 <= v <= 1e308 else None
    except ValueError:
        return None


def sse_usage(raw: bytes):
    """Usage from a streamed Responses API body (Codex CLI): last event carrying response.usage."""
    found = None
    for line in raw.decode("utf-8", "replace").splitlines():
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:].strip())
        except ValueError:
            continue
        response = ev.get("response") if isinstance(ev, dict) else None
        u = response.get("usage") if isinstance(response, dict) else None
        if isinstance(u, dict):
            found = u
    if not found:
        return None
    inp, outp = found.get("input_tokens"), found.get("output_tokens")
    total = found.get("total_tokens")
    if total is None and valid_tokens(inp) and valid_tokens(outp):
        total = inp + outp
    if not isinstance(total, int) or isinstance(total, bool):
        return None
    return {"prompt_tokens": inp, "completion_tokens": outp, "total_tokens": total}


class BudgetProxy:
    def __init__(self, control, upstream_base: str, secret_getter, *, max_tokens_default: int = 8192,
                 cost_cap_usd: float | None = None, require_known_cost: bool = False, prompt_estimator=None,
                 step_cap=None):
        self.control = control
        self.upstream = upstream_base.rstrip("/")
        self._secret = secret_getter
        self.max_tokens_default = max_tokens_default
        self._estimator = prompt_estimator or estimate_prompt_tokens
        self.cost_cap_usd = cost_cap_usd
        self.require_known_cost = require_known_cost or cost_cap_usd is not None
        self.upstream_timeout = float(os.environ.get("MINISWE_PROXY_TIMEOUT_SEC", "600") or 600)
        self.lock = threading.RLock()
        self.ledger = BudgetLedger(
            control.run_dir, seed_spent=int(control.state.get("totalTokens") or 0),
            token_cap=control.max_total_tokens, step_cap=step_cap,
            cost_capped=cost_cap_usd is not None, cost_cap_usd=cost_cap_usd,
            require_cost=self.require_known_cost,
            seed_cost=control.state.get("knownCostUsd") or 0.0,
            seed_unknown_cost=control.state.get("costUnknownCalls") or 0,
        )
        self.recovered = self.ledger.recover()
        snapshot = self.ledger.snapshot()
        self.require_known_cost = snapshot["requireCost"]
        self.cost_capped = snapshot["costCapped"]
        self.reserved = 0
        self.forwarded = 0
        self.blocked = 0
        st = control.state
        st["knownCostUsd"] = snapshot["knownCostUsd"]
        st["costUnknownCalls"] = snapshot["costUnknownCalls"]
        st.setdefault("proxyEvents", [])
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.ledger.close()

    def _event(self, kind: str, **kw):
        with self.lock:
            ev = {"kind": kind, "at": round(time.time(), 3), **kw}
            self.control.state["proxyEvents"].append(ev)
            self.control.state["proxyEvents"] = self.control.state["proxyEvents"][-200:]
            self.control.save_state()

    def reserve(self, body: dict, *, invocation=None, path="", pool: str = "execution",
                member_id: str | None = None, goal_id: str | None = None,
                phase: str = "attempt", max_cost_usd: float | None = None) -> tuple[bool, dict]:
        if not isinstance(body, dict) or not body:
            return False, {"reason": "invalid_request"}
        if invocation is not None and not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", invocation):
            return False, {"reason": "invalid_invocation"}
        limits = [body[k] for k in ("max_tokens", "max_completion_tokens", "max_output_tokens") if k in body]
        mt = limits[0] if limits else self.max_tokens_default
        if (len(limits) > 1 or not valid_tokens(mt) or not mt or
                any(body.get(k, 1) != 1 for k in ("n", "best_of"))):
            return False, {"reason": "invalid_completion_limit"}
        if not limits:
            body = {**body, "max_output_tokens" if path.endswith("/responses") else "max_tokens": mt}
        est = self._estimator(body)
        if not valid_tokens(est):
            return False, {"reason": "invalid_prompt_estimate"}
        need = est + mt
        digest = hashlib.sha256(json.dumps([path, body], sort_keys=True).encode()).hexdigest()
        with self.lock:
            st = self.control.state
            if self.require_known_cost and (st.get("costUnknownCalls") or self.reserved):
                return False, {"reason": "unknown_cost_fail_closed", "reservedTokens": need}
            if self.cost_capped and max_cost_usd is None:
                return False, {"reason": "cost_upper_bound_unavailable"}
            ok, info = self.ledger.reserve(
                need, self.control.max_total_tokens, invocation=invocation, request_hash=digest,
                pool=pool, member_id=member_id, goal_id=goal_id, phase=phase, max_cost_usd=max_cost_usd,
            )
            if not ok:
                return False, info
            self.reserved += need
            return True, {**info, "estimatedPromptTokens": est, "maxTokensReserve": mt}

    def release(self, need: int, usage: dict | None, cost, lease_id: str | None = None,
                forwarded_ok: bool = True, *, receipt_id=None, payload_hash: str | None = None) -> dict:
        with self.lock:
            result = self.ledger.settle(
                lease_id, usage, forwarded_ok, receipt_id=receipt_id, cost=cost, payload_hash=payload_hash
            )
            snapshot = self.ledger.snapshot()
            self.reserved = snapshot["activeReserved"]
            st = self.control.state
            if result["settled"]:
                st["knownCostUsd"] = snapshot["knownCostUsd"]
                st["costUnknownCalls"] = snapshot["costUnknownCalls"]
                self.control.save_state()
            return result

    def _handler(proxy):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, status: int, payload: bytes):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n)
                try:
                    body = json.loads(raw or b"{}")
                except ValueError:
                    body = {}
                path = self.path[3:] if self.path.startswith("/v1/") else self.path
                inv_hdr = self.headers.get("X-Budget-Invocation")
                pool_hdr = (self.headers.get("X-Budget-Pool") or "execution").strip() or "execution"
                member_hdr = self.headers.get("X-Budget-Member") or None
                goal_hdr = self.headers.get("X-Budget-Goal") or None
                phase_hdr = (self.headers.get("X-Budget-Phase") or "attempt").strip() or "attempt"
                max_cost = _parse_max_cost(self.headers.get("X-Budget-Max-Cost"))
                ok, info = proxy.reserve(
                    body, invocation=inv_hdr, path=path, pool=pool_hdr,
                    member_id=member_hdr, goal_id=goal_hdr, phase=phase_hdr, max_cost_usd=max_cost,
                )
                if not ok:
                    if inv_hdr and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", inv_hdr):
                        info["invocation"] = inv_hdr
                    proxy.blocked += 1
                    proxy._event("blocked_before_forward", **info)
                    return self._reply(403, json.dumps({"error": {"message": info["reason"], "type": "host_budget_gate",
                                                                  **info}}).encode())
                need = info["reservedTokens"]
                lease_id = info.get("leaseId")
                if not any(k in body for k in ("max_tokens", "max_completion_tokens", "max_output_tokens")):
                    body["max_output_tokens" if path.endswith("/responses") else "max_tokens"] = info["maxTokensReserve"]
                    raw = json.dumps(body).encode()
                headers = {k: v for k, v in self.headers.items()
                           if k.lower() not in AUTH_HEADER_NAMES | BUDGET_HEADERS | {"host", "content-length", "connection", "accept-encoding"}}
                if urlsplit(proxy.upstream).hostname in ("127.0.0.1", "localhost", "::1"):
                    headers["X-Budget-Invocation"] = info["invocation"]
                    headers["X-Budget-Pool"] = pool_hdr
                    if member_hdr:
                        headers["X-Budget-Member"] = member_hdr
                    if goal_hdr:
                        headers["X-Budget-Goal"] = goal_hdr
                    if phase_hdr:
                        headers["X-Budget-Phase"] = phase_hdr
                headers["User-Agent"] = "curl/8.5.0"
                headers["Content-Type"] = "application/json"
                secret = proxy._secret()
                if secret:
                    headers["Authorization"] = "Bearer " + secret
                req = urllib.request.Request(proxy.upstream + path, data=raw, method="POST", headers=headers)
                # Fence dispatch BEFORE outbound I/O so cancel_unsent cannot release an in-flight call.
                grant = proxy.ledger.mark_dispatched(lease_id)
                if grant.get("ok") is not True:
                    proxy.blocked += 1
                    proxy._event("blocked_before_forward", reason=grant.get("reason") or "already_dispatched",
                                 invocation=info.get("invocation"), leaseId=lease_id)
                    return self._reply(409, json.dumps({"error": {"message": grant.get("code") or "ALREADY_MARKED",
                                                                  "type": "host_budget_gate", **grant}}).encode())
                proxy.forwarded += 1
                usage, cost, receipt_id = None, None, None
                try:
                    with urllib.request.urlopen(req, timeout=proxy.upstream_timeout) as r:
                        status, resp = r.status, r.read()
                except urllib.error.HTTPError as e:
                    status = e.code
                    try:
                        resp = e.read()
                    except Exception:  # noqa: BLE001
                        resp = b""
                except Exception as e:  # noqa: BLE001
                    status, resp = 599, json.dumps({"error": {"message": "proxy_upstream_error: " + type(e).__name__}}).encode()
                payload_hash = hashlib.sha256(resp).hexdigest() if status == 200 and resp else None
                try:
                    parsed = json.loads(resp)
                    if isinstance(parsed, dict):
                        usage = parsed.get("usage") if status == 200 else None
                        cost = extract_cost(parsed) if status == 200 else None
                        rid = parsed.get("receipt_id")
                        if isinstance(rid, str) and 0 < len(rid) <= 256:
                            receipt_id = rid
                except ValueError:
                    if status == 200 and resp.lstrip().startswith((b"event:", b"data:")):
                        usage = sse_usage(resp)
                result = proxy.release(
                    need, usage if status == 200 else None, cost, lease_id,
                    forwarded_ok=(status == 200), receipt_id=receipt_id, payload_hash=payload_hash,
                )
                if status == 200 and usage is None:
                    proxy._event("usage_missing_in_response")
                known = usage_counts(usage) if result["settled"] else None
                gate = (status == 403 and urlsplit(proxy.upstream).hostname in ("127.0.0.1", "localhost", "::1")
                        and b"host_budget_gate" in resp)
                proxy._event(
                    "forwarded", sharedGateBlocked=gate, status=status, reservedTokens=need,
                    invocation=info["invocation"], leaseId=lease_id, receiptId=result.get("receiptId"),
                    pool=pool_hdr, memberId=member_hdr, totalTokens=known[0] if known else None,
                    chargedTokens=result.get("charged"),
                    settlement=result.get("reason") or ("actual_usage" if known else "reserved_charged_usage_unknown"),
                    costUsd=cost, costKnown=cost is not None,
                )
                if result.get("reason") == "receipt_conflict":
                    return self._reply(502, b'{"error":{"message":"receipt_conflict"}}')
                return self._reply(status, resp)
        return H
