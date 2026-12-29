"""Zero-LLM crash/SIGKILL/restart budget accounting test against a local mock HTTP server."""
from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
CANARY = "CANARY-CRASH-SECRET-51bd-do-not-persist"

CHILD = r'''
import json, os, sys, time, urllib.request
sys.path.insert(0, sys.argv[1])
from miniswe_adapter.budget_proxy import BudgetProxy
from miniswe_adapter.host_control import HostControl
run_dir, upstream, cap, mode = sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
control = HostControl(run_dir, e_goal_id="g-crash", max_total_tokens=cap)
proxy = BudgetProxy(control, upstream, lambda: os.environ.get("CANARY_KEY_FOR_TEST", "")).start()
body = json.dumps({"model": "mock", "max_tokens": 50, "messages": [{"role": "user", "content": "hello " * 20}]}).encode()
results = []
n = 3 if mode == "complete" else 1
for _ in range(n):
    req = urllib.request.Request(proxy.base_url + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer placeholder"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            results.append(r.status)
    except urllib.error.HTTPError as e:
        results.append(e.code)
print(json.dumps({"results": results, "recovered": proxy.recovered, "ledger": proxy.ledger.snapshot()}), flush=True)
proxy.stop()
'''


class Mock:
    def __init__(self, delay=0.0, prompt=100, completion=20):
        self.delay, self.prompt, self.completion = delay, prompt, completion
        self.hits = 0
        self.auths = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(n)
                outer.hits += 1
                outer.auths.append(self.headers.get("Authorization") == "Bearer " + CANARY)
                if outer.delay:
                    time.sleep(outer.delay)
                body = {"choices": [{"message": {"role": "assistant", "content": "ok"}}],
                        "usage": {"prompt_tokens": outer.prompt, "completion_tokens": outer.completion,
                                  "total_tokens": outer.prompt + outer.completion}}
                data = json.dumps(body).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def ledger(run_dir):
    db = sqlite3.connect(Path(run_dir) / "budget-ledger.sqlite3")
    try:
        spent = db.execute("SELECT spent FROM totals WHERE id=1").fetchone()[0]
        leases = db.execute("SELECT status, reserved, charged FROM leases").fetchall()
    finally:
        db.close()
    return spent, leases


def scan_secret(root, secret):
    hits = []
    for p in Path(root).rglob("*"):
        if p.is_file():
            try:
                if secret.encode() in p.read_bytes():
                    hits.append(str(p))
            except OSError:
                pass
    return hits


class CrashRestartBudget(unittest.TestCase):
    def _env(self):
        env = {k: v for k, v in os.environ.items() if k != "STAGE_E_TEST_API_KEY"}
        env["CANARY_KEY_FOR_TEST"] = CANARY
        env["PYTHONPATH"] = str(BACKEND)
        return env

    def _child(self, script, run_dir, mock, cap, mode):
        return subprocess.Popen([sys.executable, str(script), str(BACKEND), str(run_dir), mock.url, str(cap), mode],
                                env=self._env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_sigkill_inflight_then_restart_charges_lease_and_never_resets(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / "run"
            script = root / "child.py"
            script.write_text(CHILD)
            mock = Mock(delay=8.0)
            try:
                cap = 100000
                p = self._child(script, run_dir, mock, cap, "inflight")
                deadline = time.time() + 20
                while mock.hits < 1 and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(mock.hits, 1)
                spent, leases = ledger(run_dir)
                self.assertEqual(spent, 0)
                self.assertEqual([l[0] for l in leases], ["active"], "lease must be durable before forwarding")
                reserved = leases[0][1]
                os.kill(p.pid, signal.SIGKILL)
                p.communicate(timeout=10)  # Drain and close both child pipes after SIGKILL.
                spent, leases = ledger(run_dir)
                self.assertEqual(spent, 0)
                self.assertEqual(leases[0][0], "active")

                # restart: unsettled lease is charged fail-closed
                mock.delay = 0
                r = self._child(script, run_dir, mock, cap, "complete")
                out, err = r.communicate(timeout=60)
                self.assertEqual(r.returncode, 0, err)
                info = json.loads(out.strip().splitlines()[-1])
                self.assertEqual(info["recovered"]["chargedLeases"], 1)
                self.assertEqual(info["recovered"]["chargedTokens"], reserved)
                spent, leases = ledger(run_dir)
                statuses = sorted(l[0] for l in leases)
                self.assertEqual(statuses, ["charged_after_crash", "settled", "settled", "settled"])
                self.assertEqual(spent, reserved + 3 * 120)

                # second restart must not double count settled calls or recharge
                r2 = self._child(script, run_dir, mock, cap, "complete")
                out2, err2 = r2.communicate(timeout=60)
                self.assertEqual(r2.returncode, 0, err2)
                info2 = json.loads(out2.strip().splitlines()[-1])
                self.assertEqual(info2["recovered"]["chargedLeases"], 0)
                spent2, _ = ledger(run_dir)
                self.assertEqual(spent2, reserved + 6 * 120)
            finally:
                mock.close()
            self.assertEqual(scan_secret(root, CANARY), [])
            self.assertTrue(all(mock.auths))

    def test_restart_enforces_cap_using_persisted_spend(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / "run"
            script = root / "child.py"
            script.write_text(CHILD)
            mock = Mock(delay=0)
            try:
                # one completed call costs 120; reservation per call is request bytes + framing + 50
                r = self._child(script, run_dir, mock, 100000, "complete")
                out, err = r.communicate(timeout=60)
                self.assertEqual(r.returncode, 0, err)
                spent, _ = ledger(run_dir)
                self.assertEqual(spent, 360)
                # cap just above spent: restart must refuse, not reset to zero
                hits_before = mock.hits
                r = self._child(script, run_dir, mock, spent + 10, "complete")
                out, err = r.communicate(timeout=60)
                self.assertEqual(r.returncode, 0, err)
                info = json.loads(out.strip().splitlines()[-1])
                self.assertEqual(info["results"], [403, 403, 403])
                self.assertEqual(mock.hits, hits_before, "blocked calls must not reach upstream")
                spent_after, _ = ledger(run_dir)
                self.assertEqual(spent_after, spent)
            finally:
                mock.close()
            self.assertEqual(scan_secret(root, CANARY), [])

    def test_reservation_upper_bounds_prompt_bytes(self):
        from miniswe_adapter.budget_proxy import estimate_prompt_tokens
        body = {"messages": [{"role": "user", "content": "上下文日志" * 500}], "max_tokens": 10}
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.assertGreaterEqual(estimate_prompt_tokens(body), len(raw))


if __name__ == "__main__":
    unittest.main()
