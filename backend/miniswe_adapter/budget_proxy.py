"""Host-side in-memory credential proxy and pre-call budget reservation.

mini-swe-agent / litellm only ever see a non-secret placeholder and talk to this local proxy. The proxy
injects the real Authorization header on outbound requests, reserves estimated prompt tokens + max_tokens
against the remaining total-token budget BEFORE forwarding (fail closed), commits actual usage afterwards,
and applies fail-closed handling for unknown cost. It never writes the secret to disk.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from miniswe_adapter.budget_ledger import BudgetLedger

PLACEHOLDER_KEY = "proxy-managed-placeholder"
AUTH_HEADER_NAMES = {"authorization", "api-key", "x-api-key", "proxy-authorization"}


def estimate_prompt_tokens(body: dict) -> int:
    """Conservative upper bound: every UTF-8 byte of the full request body can be at most one token
    (byte-level BPE never emits more tokens than bytes), plus chat framing overhead per message."""
    msgs = body.get("messages") or body.get("input") or []
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    return len(raw) + 8 * (len(msgs) if isinstance(msgs, list) else 1) + 16


def extract_cost(resp: dict):
    for k in ("cost_usd", "cost"):
        v = resp.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    u = resp.get("usage") or {}
    for k in ("cost_usd", "cost"):
        v = u.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def sse_usage(raw: bytes):
    """Usage from a streamed Responses API body (Codex CLI): last event carrying response.usage.
    Returns a chat-style usage dict, or None when no usage event is present (caller then charges reservation)."""
    found = None
    for line in raw.decode("utf-8", "replace").splitlines():
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:].strip())
        except ValueError:
            continue
        u = (ev.get("response") or {}).get("usage") if isinstance(ev, dict) else None
        if isinstance(u, dict):
            found = u
    if not found:
        return None
    inp, outp = found.get("input_tokens"), found.get("output_tokens")
    total = found.get("total_tokens")
    if not isinstance(total, int) and isinstance(inp, int) and isinstance(outp, int):
        total = inp + outp
    if not isinstance(total, int) or isinstance(total, bool):
        return None
    return {"prompt_tokens": inp, "completion_tokens": outp, "total_tokens": total}


class BudgetProxy:
    def __init__(self, control, upstream_base: str, secret_getter, *, max_tokens_default: int = 8192,
                 cost_cap_usd: float | None = None, require_known_cost: bool = False, prompt_estimator=None):
        self.control = control
        self.upstream = upstream_base.rstrip("/")
        self._secret = secret_getter  # callable returning the real key; kept only in memory
        self.max_tokens_default = max_tokens_default
        self._estimator = prompt_estimator or estimate_prompt_tokens
        self.cost_cap_usd = cost_cap_usd
        self.require_known_cost = require_known_cost or cost_cap_usd is not None
        self.upstream_timeout = float(os.environ.get("MINISWE_PROXY_TIMEOUT_SEC", "600") or 600)
        self.lock = threading.Lock()
        self.ledger = BudgetLedger(control.run_dir, seed_spent=int(control.state.get("totalTokens") or 0))
        self.recovered = self.ledger.recover()
        self.reserved = 0
        self.forwarded = 0
        self.blocked = 0
        st = control.state
        st.setdefault("knownCostUsd", 0.0)
        st.setdefault("costUnknownCalls", 0)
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

    def _event(self, kind: str, **kw):
        ev = {"kind": kind, "at": round(time.time(), 3), **kw}
        self.control.state["proxyEvents"].append(ev)
        self.control.state["proxyEvents"] = self.control.state["proxyEvents"][-200:]
        self.control.save_state()

    def reserve(self, body: dict) -> tuple[bool, dict]:
        est = self._estimator(body)
        mt = body.get("max_tokens") or body.get("max_completion_tokens") or self.max_tokens_default
        need = est + int(mt)
        with self.lock:
            st = self.control.state
            if self.require_known_cost and st.get("costUnknownCalls"):
                return False, {"reason": "unknown_cost_fail_closed", "reservedTokens": need}
            if self.cost_cap_usd is not None and st.get("knownCostUsd", 0.0) >= self.cost_cap_usd:
                return False, {"reason": f"cost_budget_exhausted:{st.get('knownCostUsd')}/{self.cost_cap_usd}"}
            ok, info = self.ledger.reserve(need, self.control.max_total_tokens)
            if not ok:
                return False, info
            self.reserved += need
            return True, {"reservedTokens": need, "estimatedPromptTokens": est, "maxTokensReserve": int(mt),
                          "leaseId": info["leaseId"]}

    def release(self, need: int, usage: dict | None, cost, lease_id: str | None = None,
                forwarded_ok: bool = True) -> None:
        with self.lock:
            self.reserved = max(0, self.reserved - need)
            if lease_id:
                self.ledger.settle(lease_id, usage, forwarded_ok)
            st = self.control.state
            if cost is None:
                if usage is not None:
                    st["costUnknownCalls"] = int(st.get("costUnknownCalls", 0)) + 1
            else:
                st["knownCostUsd"] = float(st.get("knownCostUsd", 0.0)) + float(cost)
            self.control.save_state()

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
                ok, info = proxy.reserve(body)
                if not ok:
                    proxy.blocked += 1
                    proxy._event("blocked_before_forward", **info)
                    return self._reply(403, json.dumps({"error": {"message": info["reason"], "type": "host_budget_gate",
                                                                  **info}}).encode())
                need = info["reservedTokens"]
                lease_id = info.get("leaseId")
                if not (body.get("max_tokens") or body.get("max_completion_tokens")):
                    # Cap completion at the amount reserved, so the provider cannot exceed the reservation.
                    body["max_tokens"] = int(proxy.max_tokens_default)
                    raw = json.dumps(body).encode()
                path = self.path[3:] if self.path.startswith("/v1/") else self.path
                headers = {k: v for k, v in self.headers.items()
                           if k.lower() not in AUTH_HEADER_NAMES | {"host", "content-length", "connection",
                                                                      "accept-encoding"}}
                headers["User-Agent"] = "curl/8.5.0"
                headers["Content-Type"] = "application/json"
                secret = proxy._secret()
                if secret:
                    headers["Authorization"] = "Bearer " + secret
                req = urllib.request.Request(proxy.upstream + path, data=raw, method="POST", headers=headers)
                proxy.forwarded += 1
                usage, cost = None, None
                try:
                    with urllib.request.urlopen(req, timeout=proxy.upstream_timeout) as r:
                        status, resp = r.status, r.read()
                except urllib.error.HTTPError as e:
                    status = e.code
                    try:
                        resp = e.read()
                    except Exception:  # noqa: BLE001 body dropped mid-response
                        resp = b""
                except Exception as e:  # noqa: BLE001 timeout / connection error
                    status, resp = 599, json.dumps({"error": {"message": "proxy_upstream_error: " + type(e).__name__}}).encode()
                try:
                    parsed = json.loads(resp)
                    if isinstance(parsed, dict):
                        usage = parsed.get("usage") if status == 200 else None
                        cost = extract_cost(parsed) if status == 200 else None
                except ValueError:
                    if status == 200 and resp.lstrip().startswith((b"event:", b"data:")):
                        usage = sse_usage(resp)
                proxy.release(need, usage if status == 200 else None, cost, lease_id,
                              forwarded_ok=(status == 200))
                if status == 200 and usage is None:
                    proxy._event("usage_missing_in_response")
                known = isinstance((usage or {}).get("total_tokens"), int) and not isinstance((usage or {}).get("total_tokens"), bool)
                proxy._event("forwarded", status=status, reservedTokens=need,
                             totalTokens=(usage or {}).get("total_tokens") if known else None,
                             chargedTokens=(usage or {}).get("total_tokens") if known else need,
                             settlement="actual_usage" if known else "reserved_charged_usage_unknown",
                             costUsd=cost, costKnown=cost is not None)
                return self._reply(status, resp)
        return H
