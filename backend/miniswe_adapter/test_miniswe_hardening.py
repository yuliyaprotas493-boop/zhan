"""Zero-LLM hardening tests: canary secret never on disk, pre-call token reservation, unknown-cost fail-closed,
and real cross-process recovery against a local mock OpenAI-compatible server."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
PY = sys.executable
CANARY = "CANARY-SECRET-7f3a9c2e-do-not-persist"
ADAPTER = BACKEND / "miniswe_adapter"


def bash_call(idx, cmd, prompt, completion, cost=None):
    body = {"id": f"mock-{idx}", "object": "chat.completion", "created": 0, "model": "mock",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": f"step {idx}",
                "tool_calls": [{"id": f"call{idx}", "type": "function",
                                "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}}]}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}}
    if cost is not None:
        body["cost_usd"] = cost
    return body


class MockUpstream:
    """Scripted OpenAI-compatible server. Records every request and whether the injected auth header matched."""

    def __init__(self, log_path: Path, script: list[dict], expect_secret: str):
        self.log_path, self.script, self.expect = Path(log_path), script, expect_secret
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                req = json.loads(self.rfile.read(n) or b"{}")
                seen = len(outer.log_path.read_text().splitlines()) if outer.log_path.exists() else 0
                auth_ok = self.headers.get("Authorization") == "Bearer " + outer.expect
                with open(outer.log_path, "a") as f:
                    f.write(json.dumps({"n": seen + 1, "authOk": auth_ok,
                                        "messages": len(req.get("messages") or [])}) + "\n")
                resp = outer.script[min(seen, len(outer.script) - 1)]
                data = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def requests(self):
        if not self.log_path.exists():
            return []
        return [json.loads(l) for l in self.log_path.read_text().splitlines()]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def scan_secret(roots, secret) -> list[str]:
    hits = []
    for root in roots:
        for p in Path(root).rglob("*"):
            if p.is_file():
                try:
                    if secret.encode() in p.read_bytes():
                        hits.append(str(p))
                except OSError:
                    pass
    return hits


def run_adapter(run_dir, cand, task, mock_url, extra_env=None, resume=False):
    env = {k: v for k, v in os.environ.items() if k != "STAGE_E_TEST_API_KEY"}
    env.update(MINISWE_API_BASE=mock_url, MINISWE_KEY_ENV="CANARY_KEY_FOR_TEST", CANARY_KEY_FOR_TEST=CANARY,
               MINISWE_E_GOAL_ID="g-harden", PYTHONPATH=str(BACKEND))
    env.update(extra_env or {})
    args = [PY, str(ADAPTER / "runner.py"), str(run_dir), str(cand), str(task)] + (["--resume"] if resume else [])
    return subprocess.run(args, env=env, capture_output=True, text=True, timeout=300)


def last_session(run_dir):
    files = sorted(Path(run_dir).glob("session-*.json"), key=lambda p: p.stat().st_mtime)
    return json.loads(files[-1].read_text())


class Hardening(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.cand = self.root / "cand"
        self.cand.mkdir()
        (self.cand / "a.txt").write_text("hello\n")
        self.task = self.root / "task.txt"
        self.task.write_text("edit files")
        self.run_dir = self.root / "run"

    def tearDown(self):
        self.td.cleanup()

    def test_canary_secret_never_written_to_disk(self):
        mock = MockUpstream(self.root / "mock.jsonl", [
            bash_call(1, "echo one >> log.txt", 100, 10),
            bash_call(2, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT", 150, 10)], CANARY)
        try:
            p = run_adapter(self.run_dir, self.cand, self.task, mock.url, {"MINISWE_MAX_TOKENS": "300000"})
        finally:
            mock.close()
        self.assertEqual(last_session(self.run_dir)["exitStatus"], "Submitted", p.stdout + p.stderr)
        reqs = mock.requests()
        self.assertEqual(len(reqs), 2)
        self.assertTrue(all(r["authOk"] for r in reqs), "proxy must inject the real key upstream")
        self.assertEqual(scan_secret([self.root], CANARY), [])
        traj = json.loads((self.run_dir / "trajectory.json").read_text())
        self.assertEqual(traj["info"]["config"]["model"]["model_kwargs"]["api_key"], "<redacted>")

    def test_pre_call_reservation_blocks_before_upstream_and_never_exceeds_cap(self):
        mock = MockUpstream(self.root / "mock.jsonl", [bash_call(1, "echo one >> log.txt", 1000, 100)], CANARY)
        cap = 3000
        try:
            run_adapter(self.run_dir, self.cand, self.task, mock.url,
                        {"MINISWE_MAX_TOKENS": str(cap), "MINISWE_MAX_STEPS": "18"})
            received = len(mock.requests())
        finally:
            mock.close()
        st = json.loads((self.run_dir / "adapter-state.json").read_text())
        self.assertLessEqual(st["totalTokens"], cap)
        blocked = [e for e in st["proxyEvents"] if e["kind"] == "blocked_before_forward"]
        self.assertTrue(blocked, st["proxyEvents"])
        self.assertEqual(blocked[0]["reason"], "pre_call_token_reservation_exceeds_budget")
        self.assertEqual(received, len([e for e in st["proxyEvents"] if e["kind"] == "forwarded"]),
                                "blocked request must not reach upstream")
        self.assertLess(received, 18)

    def test_unknown_cost_fail_closed_and_known_cost_within_cap_succeeds(self):
        mock = MockUpstream(self.root / "mock.jsonl", [bash_call(1, "echo one >> log.txt", 100, 10)], CANARY)
        try:
            run_adapter(self.run_dir, self.cand, self.task, mock.url, {"MINISWE_REQUIRE_KNOWN_COST": "1"})
            unknown_received = len(mock.requests())
        finally:
            mock.close()
        st = json.loads((self.run_dir / "adapter-state.json").read_text())
        self.assertEqual(unknown_received, 1)
        self.assertTrue(any(e.get("reason") == "unknown_cost_fail_closed" for e in st["proxyEvents"] + st["stops"]),
                        st["proxyEvents"])
        self.assertEqual(last_session(self.run_dir)["exitStatus"], "GateStopped")
        rows = [json.loads(l) for l in (self.run_dir / "unified-receipts.jsonl").read_text().splitlines()]
        self.assertTrue(all(r["costUsd"] is None and r["costKnown"] is False for r in rows))

        run2, log2 = self.root / "run2", self.root / "mock2.jsonl"
        mock2 = MockUpstream(log2, [
            bash_call(1, "echo one >> log.txt", 100, 10, cost=0.01),
            bash_call(2, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT", 120, 10, cost=0.01)], CANARY)
        try:
            run_adapter(run2, self.cand, self.task, mock2.url,
                        {"MINISWE_REQUIRE_KNOWN_COST": "1", "MINISWE_COST_CAP_USD": "1.0"})
        finally:
            mock2.close()
        self.assertEqual(last_session(run2)["exitStatus"], "Submitted")
        st2 = json.loads((run2 / "adapter-state.json").read_text())
        self.assertFalse(any(e.get("reason") == "unknown_cost_fail_closed" for e in st2["proxyEvents"]))
        self.assertAlmostEqual(st2["knownCostUsd"], 0.02)


class CrossProcessRecovery(unittest.TestCase):
    def test_process_b_resumes_without_replay_and_acceptance_passes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base, cand = root / "base", root / "cand"
            for d in (base, cand):
                d.mkdir()
                (d / "a.txt").write_text("hello\n")
            task = root / "task.txt"
            task.write_text("create helper")
            run_dir = root / "run"
            script = [bash_call(1, "echo one >> log.txt", 100, 10),
                      bash_call(2, "echo two >> log.txt", 150, 10),
                      bash_call(3, "printf 'VALUE = 1\\n' > helper.py", 200, 10),
                      bash_call(4, "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT", 250, 10)]
            mock = MockUpstream(root / "mock.jsonl", script, CANARY)
            try:
                a = run_adapter(run_dir, cand, task, mock.url, {"MINISWE_PAUSE_AFTER_CALLS": "2"})
                self.assertIsNotNone(a.returncode)
                sa = last_session(run_dir)
                self.assertEqual(sa["exitStatus"], "GateStopped", a.stdout + a.stderr)
                self.assertIn("host_pause_after_calls", json.dumps(sa["stops"]))
                pid_a = sa["pid"]
                after_a = len(mock.requests())
                self.assertEqual(after_a, 2)
                self.assertEqual((cand / "log.txt").read_text().split(), ["one", "two"])
                b = run_adapter(run_dir, cand, task, mock.url, resume=True)
                sb = last_session(run_dir)
            finally:
                mock.close()
            self.assertNotEqual(pid_a, sb["pid"])
            self.assertTrue(sb["resume"])
            self.assertEqual(sb["exitStatus"], "Submitted", b.stdout + b.stderr)
            reqs = mock.requests()
            self.assertEqual(len(reqs), 4, "process B must continue with request 3, no replay")
            self.assertEqual((cand / "log.txt").read_text().split(), ["one", "two"])
            self.assertTrue((cand / "helper.py").exists())
            rows = [json.loads(l) for l in (run_dir / "unified-receipts.jsonl").read_text().splitlines()]
            ids = [r["invocationId"] for r in rows]
            self.assertEqual(len(ids), len(set(ids)), "receipts must not be duplicated")
            model_rows = [r for r in rows if r["kind"] == "miniswe_model_call"]
            self.assertEqual(len(model_rows), 4)
            db = sqlite3.connect(run_dir / "genai-spans.sqlite3")
            for r in rows:
                got = db.execute("select actual_cost_usd from spans where span_id=?", (r["invocationId"],)).fetchone()
                self.assertIsNotNone(got)
                self.assertIsNone(got[0])
            self.assertEqual(scan_secret([root], CANARY), [])
            from miniswe_adapter import host_acceptance
            from stage_e.evidence_progress import candidate_revision
            ratchet = root / "ratchet.json"
            ratchet.write_text(json.dumps({"legacy_ceilings": {}}))
            res = host_acceptance.accept(base, cand, [{"id": "helper", "command": "grep -q 'VALUE = 1' helper.py"}],
                                         ratchet, expected_revision=candidate_revision(cand))
            self.assertTrue(res["passed"], res)
            self.assertEqual(res["sizeAndSafetyGate"]["changedFiles"], ["helper.py", "log.txt"])


if __name__ == "__main__":
    unittest.main()
