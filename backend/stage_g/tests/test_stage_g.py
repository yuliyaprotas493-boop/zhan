"""Stage G unit + integration tests (zero real model calls; local mock upstream only)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from stage_g import registry  # noqa: E402
from stage_g.artifacts import ArtifactStore, sha256_bytes  # noqa: E402
from stage_g.budget import UnifiedBudget  # noqa: E402
from stage_g.org_planner import OrgPlanner, validate_plan  # noqa: E402
from stage_g.org_runner import run_org  # noqa: E402
from stage_g.tests.mock_upstream import MockUpstream, chat_reply  # noqa: E402

REG = {"models": [{"id": "deepseek-v4.1-flash-1214", "model_family": "deepseek", "status": "unverified"},
                  {"id": "glm-5.3-flash", "model_family": "zhipu", "status": "unverified"},
                  {"id": "dead-model", "model_family": "openai", "status": "unavailable"}]}


def seat(sid, model="deepseek-v4.1-flash-1214", share=0.5, deps=None, scope=None):
    return {"seat_id": sid, "role": "r", "responsibility": "do " + sid, "model": model,
            "workspace_scope": scope or ["candidate"], "depends_on": deps or [], "handoff_contract": "h",
            "budget_share": share}


class RegistryHonesty(unittest.TestCase):
    def test_listed_is_unverified_and_cost_null(self):
        old = os.environ.get("STAGE_E_TEST_API_KEY")
        os.environ["STAGE_E_TEST_API_KEY"] = "present-for-test"
        try:
            reg = registry.build_registry(live_probe=True, probe_fn=lambda: {
                "endpoint": "x", "httpStatus": 200, "models": ["deepseek-v4.1-flash-1214", "glm-5.3-flash"],
                "error": None, "keyEnvPresent": True})
        finally:
            if old is None:
                os.environ.pop("STAGE_E_TEST_API_KEY", None)
            else:
                os.environ["STAGE_E_TEST_API_KEY"] = old
        by = {m["id"]: m for m in reg["models"]}
        recorded_ok = {r["model"] for r in registry.recorded_probes() if r.get("ok")}
        self.assertEqual(by["glm-5.3-flash"]["status"], "available" if "glm-5.3-flash" in recorded_ok else "unverified")
        self.assertEqual(by["deepseek-v4.1-flash-1214"]["status"],
                         "available" if "deepseek-v4.1-flash-1214" in recorded_ok else "unverified")
        self.assertIn(by["deepseek-v4.1-flash-1214"]["status"], ("available", "unverified"))
        self.assertTrue(all(m["cost_usd"] is None for m in reg["models"]))
        self.assertEqual(reg["bots"][0]["status"], "unavailable")

    def test_failed_probe_recorded_and_missing_key_unavailable(self):
        old = os.environ.pop("STAGE_E_TEST_API_KEY", None)
        try:
            p = registry.probe_models()
            self.assertEqual(p["error"], "key_env_missing")
            reg = registry.build_registry(live_probe=True, probe_fn=lambda: {
                "endpoint": "x", "httpStatus": 401, "models": [], "error": "http_error", "keyEnvPresent": True})
        finally:
            if old is not None:
                os.environ["STAGE_E_TEST_API_KEY"] = old
        self.assertTrue(any("probe failed" in g and "401" in g for g in reg["missing_gaps"]))
        self.assertTrue(all(m["status"] == "unavailable" for m in reg["models"]))

    def test_review_independence_labels(self):
        self.assertEqual(registry.review_independence(["deepseek-v4.1-flash-1214"], "deepseek-v4-pro"), "same_family")
        self.assertEqual(registry.review_independence(["deepseek-v4.1-flash-1214"], "glm-5.3-flash"), "cross_family")
        self.assertEqual(registry.review_independence(["deepseek-v4.1-flash-1214", "glm-5.3-flash"], "glm-5.3"),
                         "same_family")
        self.assertEqual(registry.review_independence(["deepseek-v4.1-flash-1214"], None), "not_reviewed")


class PlannerAdmission(unittest.TestCase):
    def test_dynamic_team_and_solo_admitted(self):
        team = {"mode": "team", "seats": [seat("a", share=0.4), seat("b", "glm-5.3-flash", 0.4, ["a"])],
                "reviewer": {"model": "glm-5.3-flash"}}
        v = validate_plan(team, REG, {"maxTotalTokens": 1000})
        self.assertTrue(v["ok"], v["errors"])
        self.assertEqual(v["plan"]["seats"][0]["token_share"], 400)
        solo = validate_plan({"mode": "solo", "seats": [seat("s", share=1.0)]}, REG, {"maxTotalTokens": 1000})
        self.assertTrue(solo["ok"], solo["errors"])

    def test_admission_rejects_authority_violations(self):
        cases = [
            {"mode": "team", "seats": [seat("a", share=0.7), seat("b", share=0.7)]},
            {"mode": "solo", "seats": [seat("a"), seat("b")]},
            {"mode": "team", "seats": [seat("a", "made-up-model"), seat("b")]},
            {"mode": "team", "seats": [seat("a", "dead-model"), seat("b")]},
            {"mode": "team", "seats": [seat("a", scope=["/etc"]), seat("b")]},
            {"mode": "team", "seats": [seat("a", scope=["../x"]), seat("b")]},
            {"mode": "team", "seats": [seat("a", deps=["b"]), seat("b", deps=["a"])]},
            {"mode": "team", "seats": [seat("a", deps=["zz"]), seat("b")]},
            {"mode": "solo", "seats": [dict(seat("a", share=1.0), network=True)]},
        ]
        for c in cases:
            self.assertFalse(validate_plan(c, REG, {"maxTotalTokens": 1000})["ok"], c)
        self.assertFalse(validate_plan(None, REG, {})["ok"])


class BudgetAndArtifacts(unittest.TestCase):
    def test_unified_cap_blocks_before_forward_and_cost_null(self):
        up = MockUpstream(lambda body, n: chat_reply('{"ok": true}', 50, 10))
        with tempfile.TemporaryDirectory() as td:
            b = UnifiedBudget(Path(td), max_total_tokens=400, max_steps=10, upstream=up.base)
            try:
                r1 = b.chat("planner", "deepseek-v4.1-flash-1214", [{"role": "user", "content": "x"}], max_tokens=100)
                self.assertTrue(r1["ok"], r1)
                results = [b.chat("reviewer", "glm-5.3-flash", [{"role": "user", "content": "y" * 300}],
                                  max_tokens=300) for _ in range(4)]
                s = b.summary()
            finally:
                b.close()
                up.close()
        self.assertLessEqual(s["ledgerSpentTokens"], 400)
        self.assertTrue(any(not r["ok"] for r in results) or s["ledgerSpentTokens"] <= 400)
        self.assertIsNone(s["cost_usd"])
        self.assertTrue(all(c["cost_usd"] is None for c in s["calls"]))
        self.assertEqual({c["role"] for c in s["calls"]}, {"planner", "reviewer"})

    def test_step_cap_blocks_host_calls(self):
        up = MockUpstream(lambda body, n: chat_reply("{}"))
        with tempfile.TemporaryDirectory() as td:
            b = UnifiedBudget(Path(td), max_total_tokens=10**6, max_steps=1, upstream=up.base)
            try:
                self.assertTrue(b.chat("planner", "deepseek-v4.1-flash-1214", [{"role": "user", "content": "x"}])["ok"])
                r = b.chat("reviewer", "glm-5.3-flash", [{"role": "user", "content": "x"}])
            finally:
                b.close()
                up.close()
        self.assertFalse(r["ok"])
        self.assertIn("step_budget_exhausted", r["error"])
        self.assertEqual(len(up.requests), 1)

    def test_artifact_receipts_sha256(self):
        with tempfile.TemporaryDirectory() as td:
            st = ArtifactStore(Path(td))
            rec = st.put_bytes("a.txt", b"hello", seat_id="s1", kind="candidate_change")
            self.assertEqual(rec["sha256"], sha256_bytes(b"hello"))
            self.assertEqual(rec["producerSeat"], "s1")
            self.assertEqual(rec["preview"], "hello")
            self.assertTrue(st.verify()["ok"])
            (st.dir / rec["sha256"]).write_bytes(b"tampered")
            self.assertFalse(st.verify()["ok"])


def fake_seat_factory(script):
    calls = []

    def runner(seat_run_dir, candidate, task, *, model, shared_proxy_base, max_steps, max_tokens):
        calls.append({"dir": str(seat_run_dir), "task": task, "model": model, "max_steps": max_steps,
                      "max_tokens": max_tokens})
        return script(len(calls), Path(candidate), task)
    runner.calls = calls
    return runner


class OrgFlow(unittest.TestCase):
    def _src(self, td):
        src = Path(td) / "src"
        src.mkdir()
        (src / "app.py").write_text("x = 1\n")
        return src

    def test_team_run_handoff_review_label_and_budget(self):
        plan = {"mode": "team", "rationale": "split", "reviewer": {"model": "glm-5.3-flash"},
                "seats": [seat("inv", share=0.3), seat("fix", share=0.5, deps=["inv"])]}

        def respond(body, n):
            if body["model"] == "glm-5.3-flash":
                return chat_reply('{"verdict": "pass", "reasons": ["ok"]}')
            return chat_reply(json.dumps(plan))

        def script(n, cand, task):
            if n == 2:
                self.assertIn("Handoff from previous seats", task)
                self.assertIn("notes.md", task)
            name = "notes.md" if n == 1 else "app.py"
            (cand / name).write_text(f"changed by seat {n}\n")
            return {"returncode": 0, "exitStatus": "Submitted", "wallSec": 0.1}

        up = MockUpstream(respond)
        try:
            with tempfile.TemporaryDirectory() as td:
                src = self._src(td)
                fake = fake_seat_factory(script)
                st = run_org(Path(td) / "runs", {"goal": "g", "sourceDir": str(src), "upstream": up.base,
                                                 "maxSteps": 8, "maxTotalTokens": 100000,
                                                 "acceptanceChecks": [{"id": "has-notes", "command": "test -f notes.md"}]},
                             seat_runner=fake, registry=REG)
        finally:
            up.close()
        self.assertEqual([s["seatId"] for s in st["seats"]], ["inv", "fix"])
        self.assertEqual(len(st["handoffs"]), 2)
        self.assertTrue(st["passed"], st["acceptance"])
        self.assertEqual(st["reviews"][0]["independence"], "cross_family")
        self.assertTrue(st["artifactIntegrity"]["ok"])
        self.assertIsNone(st["budget"]["cost_usd"])
        self.assertTrue(st["genorg"][0]["result"]["ok"], st["genorg"])
        self.assertEqual(st["reorganizations"], [])

    def test_failed_acceptance_triggers_reorganization_preserving_artifacts(self):
        plan1 = {"mode": "solo", "seats": [seat("first", share=0.9)]}
        plan2 = {"mode": "solo", "seats": [seat("second", share=0.9)]}
        state = {"plans": 0}

        def respond(body, n):
            text = body["messages"][-1]["content"]
            if "REORGANIZE" in text:
                self.assertIn("preservedValidArtifacts", text)
                self.assertIn("failureEvidence", text)
                self.assertIn("partial.txt", text)
                return chat_reply(json.dumps(plan2))
            return chat_reply(json.dumps(plan1))

        def script(n, cand, task):
            if n == 1:
                (cand / "partial.txt").write_text("valid partial work\n")
            else:
                self.assertTrue((cand / "partial.txt").exists(), "valid artifact must be preserved")
                self.assertIn("reorganized attempt", task)
                (cand / "done.txt").write_text("done\n")
            return {"returncode": 0, "exitStatus": "Submitted", "wallSec": 0.1}

        up = MockUpstream(respond)
        try:
            with tempfile.TemporaryDirectory() as td:
                src = self._src(td)
                st = run_org(Path(td) / "runs", {"goal": "g", "sourceDir": str(src), "upstream": up.base,
                                                 "maxSteps": 10, "maxTotalTokens": 100000, "maxReorganizations": 1,
                                                 "acceptanceChecks": [{"id": "done", "command": "test -f done.txt"}]},
                             seat_runner=fake_seat_factory(script), registry=REG)
        finally:
            up.close()
        self.assertEqual(len(st["reorganizations"]), 1)
        self.assertTrue(st["reorganizations"][0]["preservedValidArtifacts"])
        self.assertFalse(st["reorganizations"][0]["failureEvidence"]["acceptancePassed"])
        self.assertEqual([s["seatId"] for s in st["seats"]], ["first", "second"])
        self.assertTrue(st["passed"])
        self.assertEqual([a["passed"] for a in st["acceptance"]], [False, True])

    def test_invalid_model_plan_is_rejected_without_execution(self):
        up = MockUpstream(lambda b, n: chat_reply(json.dumps({"mode": "solo", "seats": [seat("x", "ghost")]})))
        fake = fake_seat_factory(lambda n, c, t: {"returncode": 0})
        try:
            with tempfile.TemporaryDirectory() as td:
                st = run_org(Path(td) / "runs", {"goal": "g", "sourceDir": str(self._src(td)), "upstream": up.base},
                             seat_runner=fake, registry=REG)
        finally:
            up.close()
        self.assertEqual(st["status"], "plan_rejected")
        self.assertEqual(fake.calls, [])


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class SameOriginApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data = root / "data"
        cls.data.mkdir()
        cls.ws = root / "ws"
        cls.ws.mkdir()
        (cls.ws / "f.txt").write_text("x")
        cls.config = root / "goals.json"
        cls.config.write_text(json.dumps(dict(version=1, db=str(root / "db.sqlite"), dataDir=str(cls.data), goals=[])))
        cls.port = free_port()
        env = dict(os.environ, STAGE_G_AUTHORIZED_WORKSPACES=str(cls.ws))
        cls.proc = subprocess.Popen([sys.executable, str(REPO / "backend/orca/goal_web.py"), str(cls.config),
                                     "--port", str(cls.port)], cwd=str(REPO), env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/", timeout=1).read()
                break
            except Exception:
                if cls.proc.poll() is not None:
                    raise RuntimeError(cls.proc.stdout.read())
                time.sleep(0.1)
        cls.key = (cls.data / ".goal-web-key").read_text().strip()
        sg = cls.data / "stage-g"
        (sg / "org-x").mkdir(parents=True)
        (sg / "org-x" / "org.json").write_text(json.dumps({"orgId": "org-x", "status": "accepted", "passed": True,
                                                           "artifacts": [{"name": "a", "sha256": "ab", "preview": "p"}]}))
        (sg / "benchmarks").mkdir()
        (sg / "benchmarks" / "benchmark-real-comparison.json").write_text(json.dumps({"comparisons": [{"id": "b"}]}))

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.tmp.cleanup()

    def req(self, path, method="GET", token=True, origin=None, body=None):
        h = {}
        if token:
            h["Authorization"] = "Bearer " + self.key
        if origin:
            h["Origin"] = origin
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_reads_require_token_and_return_real_records(self):
        self.assertEqual(self.req("/api/stage-g/orgs", token=False)[0], 403)
        code, body = self.req("/api/stage-g/orgs")
        self.assertEqual(code, 200)
        self.assertEqual(body["orgs"][0]["orgId"], "org-x")
        code, body = self.req("/api/stage-g/orgs/org-x")
        self.assertEqual(body["artifacts"][0]["sha256"], "ab")
        self.assertEqual(self.req("/api/stage-g/orgs/missing")[0], 404)
        code, body = self.req("/api/stage-g/benchmarks")
        self.assertTrue(body["recorded"])
        code, body = self.req("/api/stage-g/capabilities?live=0")
        self.assertEqual(code, 200)
        self.assertIn("missing_gaps", body)
        self.assertEqual(self.req("/api/stage-e/health")[0], 200)

    def test_post_requires_same_origin_and_authorized_workspace(self):
        body = {"goal": "g", "sourceDir": str(self.ws)}
        self.assertEqual(self.req("/api/stage-g/orgs", "POST", origin="http://evil.example", body=body)[0], 403)
        self.assertEqual(self.req("/api/stage-g/orgs", "POST", token=False, origin=self.base, body=body)[0], 403)
        code, out = self.req("/api/stage-g/orgs", "POST", origin=self.base,
                             body={"goal": "g", "sourceDir": "/etc"})
        self.assertEqual(code, 403, out)


    def test_unknown_usage_reservation_is_included_in_ledger_totals(self):
        """A forwarded non-200 call with unknown usage must be counted in spent tokens and unknown calls."""
        up = MockUpstream(lambda body, n: chat_reply('{"ok": true}', 50, 10))
        with tempfile.TemporaryDirectory() as td:
            b = UnifiedBudget(Path(td), max_total_tokens=10**6, max_steps=10, upstream=up.base)
            try:
                self.assertTrue(b.chat("planner", "deepseek-v4.1-flash-1214",
                                       [{"role": "user", "content": "x"}], max_tokens=100)["ok"])
                b._record({"role": "worker", "seatId": "solo", "model": "deepseek-v4.1-flash-1214",
                           "forwarded": True, "httpStatus": 403, "totalTokens": None,
                           "chargedTokens": 105213, "settlement": "reserved_charged_usage_unknown",
                           "cost_usd": None})
                s = b.summary()
            finally:
                b.close()
                up.close()
        known = sum(c["totalTokens"] for c in s["calls"]
                    if c.get("forwarded") and isinstance(c.get("totalTokens"), int))
        self.assertEqual(s["ledgerUnknownUsageCalls"], 1)
        self.assertEqual(s["byRole"]["worker"]["unknownUsage"], 1)
        self.assertEqual(s["ledgerSpentTokens"], known + 105213)
        self.assertEqual(s["byRole"]["worker"]["totalTokens"], 105213)
        self.assertEqual(s["byRole"]["planner"]["totalTokens"], known)



if __name__ == "__main__":
    unittest.main()
