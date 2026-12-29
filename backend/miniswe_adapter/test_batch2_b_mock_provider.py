"""Local HTTP MockProvider helper for Batch 2-B budget acceptance tests."""
from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from miniswe_adapter.budget_proxy import PLACEHOLDER_KEY


class MockProvider:
    def __init__(self, mode: str = "ok", *, tokens: int = 80, receipt_id: str | None = None,
                 cost_usd: float | None = None, content: str = "ok"):
        self.mode = mode
        self.tokens = tokens
        self.receipt_id = receipt_id
        self.cost_usd = cost_usd
        self.content = content
        self.calls = 0
        self.lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(n)
                with outer.lock:
                    outer.calls += 1
                    idx = outer.calls
                if outer.mode == "drop_after_receive":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "500")
                    self.end_headers()
                    self.wfile.write(b'{"choices": [')
                    self.wfile.flush()
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.connection.close()
                    return
                body = {
                    "id": f"mock-{idx}",
                    "receipt_id": outer.receipt_id or f"rcpt-{idx}",
                    "choices": [{"message": {"role": "assistant", "content": outer.content}}],
                    "usage": {"prompt_tokens": outer.tokens // 2,
                              "completion_tokens": outer.tokens - outer.tokens // 2,
                              "total_tokens": outer.tokens},
                }
                if outer.cost_usd is not None and outer.mode != "no_price":
                    body["cost_usd"] = outer.cost_usd
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def post_proxy(base_url: str, body: dict, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    hdrs = {"Content-Type": "application/json", "Authorization": "Bearer " + PLACEHOLDER_KEY}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(body).encode(),
                                 method="POST", headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}")
        except ValueError:
            return e.code, {"raw": raw.decode("utf-8", "replace")}


def report_metrics(name: str, snap: dict, provider_calls: int) -> None:
    print(
        f"[BATCH2_B_ACCEPTANCE] {name} | "
        f"balance={snap['remainingTokens']} "
        f"reserved={snap['activeReserved']} "
        f"settled={snap['verifiedTokens']} "
        f"pending_reconcile={snap['pendingCalls']} "
        f"mock_provider_calls={provider_calls}",
        flush=True,
    )
