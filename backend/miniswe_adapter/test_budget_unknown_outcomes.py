"""Zero-LLM tests: timeout / dropped connection / unknown usage / 5xx must keep the reservation charged."""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
CANARY = "CANARY-UNKNOWN-SECRET-9c1e-do-not-persist"

CHILD = r'''
import json, os, sys, urllib.error, urllib.request
sys.path.insert(0, sys.argv[1])
from miniswe_adapter.budget_proxy import BudgetProxy
from miniswe_adapter.host_control import HostControl
run_dir, upstream, cap, n = sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
control = HostControl(run_dir, e_goal_id="g-unknown", max_total_tokens=cap)
proxy = BudgetProxy(control, upstream, lambda: os.environ.get("CANARY_KEY_FOR_TEST", "")).start()
body = json.dumps({"model": "mock", "max_tokens": 50, "messages": [{"role": "user", "content": "hello " * 20}]}).encode()
results = []
for _ in range(n):
    req = urllib.request.Request(proxy.base_url + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            results.append(r.status)
    except urllib.error.HTTPError as e:
        results.append(e.code)
events = [e for e in control.state.get("proxyEvents", []) if e["kind"] in ("forwarded", "blocked_before_forward")]
print(json.dumps({"results": results, "recovered": proxy.recovered, "ledger": proxy.ledger.snapshot(),
                  "events": events, "modelCalls": control.state["modelCalls"]}), flush=True)
proxy.stop()
'''


class Mock:
    def __init__(self, mode):
        self.mode = mode
        self.hits = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(n)
                outer.hits += 1
                mode = outer.mode
                if mode == "hang":
                    time.sleep(5)
                    return
                if mode == "drop":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "500")
                    self.end_headers()
                    self.wfile.write(b'{"choices": [')
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                if mode == "missing_usage":
                    data = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()
                    status = 200
                elif mode == "bad_json":
                    data = b"not-json{{{"
                    status = 200
                elif mode == "null_usage":
                    data = json.dumps({"choices": [], "usage": None}).encode()
                    status = 200
                elif mode in ("502", "503"):
                    data = json.dumps({"error": {"message": "upstream unavailable"}}).encode()
                    status = int(mode)
                else:
                    data = b"{}"
                    status = 500
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def leases(run_dir):
    db = sqlite3.connect(Path(run_dir) / "budget-ledger.sqlite3")
    try:
        spent = db.execute("SELECT spent FROM totals WHERE id=1").fetchone()[0]
        rows = db.execute("SELECT status, reserved, charged FROM leases ORDER BY created").fetchall()
    finally:
        db.close()
    return spent, rows


def secret_hits(root):
    hits = []
    for p in Path(root).rglob("*"):
        if p.is_file():
            try:
                if CANARY.encode() in p.read_bytes():
                    hits.append(str(p))
            except OSError:
                pass
    return hits


class UnknownOutcomeBudget(unittest.TestCase):
    def run_child(self, script, run_dir, mock, cap, n):
        env = {k: v for k, v in os.environ.items() if k != "STAGE_E_TEST_API_KEY"}
        env.update(CANARY_KEY_FOR_TEST=CANARY, PYTHONPATH=str(BACKEND), MINISWE_PROXY_TIMEOUT_SEC="1")
        p = subprocess.run([sys.executable, str(script), str(BACKEND), str(run_dir), mock.url, str(cap), str(n)],
                           env=env, capture_output=True, text=True, timeout=90)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        return json.loads(p.stdout.strip().splitlines()[-1])

    def check_mode(self, mode):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / "run"
            script = root / "child.py"
            script.write_text(CHILD)
            mock = Mock(mode)
            try:
                first = self.run_child(script, run_dir, mock, 10**9, 1)
                self.assertEqual(mock.hits, 1)
                spent, rows = leases(run_dir)
                self.assertEqual(len(rows), 1)
                reserved = rows[0][1]
                self.assertGreater(reserved, 50)
                self.assertEqual(rows[0][0], "settled")
                self.assertEqual(rows[0][2], reserved, "unknown outcome must charge the reservation, not refund it")
                self.assertEqual(spent, reserved)
                fwd = [e for e in first["events"] if e["kind"] == "forwarded"]
                self.assertEqual(fwd[-1]["settlement"], "reserved_charged_usage_unknown")
                self.assertIsNone(fwd[-1]["costUsd"])
                self.assertFalse(fwd[-1]["costKnown"])

                # cap just above the charged reservation: next call must be refused before forwarding
                cap = reserved + 10
                second = self.run_child(script, run_dir, mock, cap, 1)
                self.assertEqual(second["results"], [403])
                self.assertEqual(mock.hits, 1, "over-cap request must not reach upstream")
                self.assertEqual(second["recovered"]["chargedLeases"], 0)
                spent2, rows2 = leases(run_dir)
                self.assertEqual(spent2, reserved, "restart must not reset or double count")
                self.assertEqual(len(rows2), 1)

                # restart again with a large cap: spend stays the charged reservation
                third = self.run_child(script, run_dir, mock, 10**9, 0)
                self.assertEqual(third["ledger"]["spent"], reserved)
                self.assertEqual(third["recovered"]["chargedLeases"], 0)
            finally:
                mock.close()
            self.assertEqual(secret_hits(root), [])

    def test_timeout_keeps_reservation_charged(self):
        self.check_mode("hang")

    def test_connection_drop_mid_response_keeps_reservation_charged(self):
        self.check_mode("drop")

    def test_http_200_missing_usage_keeps_reservation_charged(self):
        self.check_mode("missing_usage")

    def test_http_200_malformed_json_keeps_reservation_charged(self):
        self.check_mode("bad_json")

    def test_http_200_null_usage_keeps_reservation_charged(self):
        self.check_mode("null_usage")

    def test_http_502_keeps_reservation_charged(self):
        self.check_mode("502")

    def test_http_503_keeps_reservation_charged(self):
        self.check_mode("503")


if __name__ == "__main__":
    unittest.main()
