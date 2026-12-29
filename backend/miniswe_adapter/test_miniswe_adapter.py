"""Zero-LLM regression for the mini-swe-agent thin adapter. No model calls: a scripted stub model is used."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
for p in (str(BACKEND), str(BACKEND / "stage_e"), str(BACKEND / "orca")):
    if p not in sys.path:
        sys.path.insert(0, p)

from minisweagent.agents.default import DefaultAgent  # noqa: E402
from minisweagent.config import builtin_config_dir, get_config_from_spec  # noqa: E402

from miniswe_adapter import host_acceptance  # noqa: E402
from miniswe_adapter.host_control import GatedModel, HostControl  # noqa: E402
from miniswe_adapter.runner import AtomicCheckpointAgent, continue_from_checkpoint  # noqa: E402
from miniswe_adapter.sandbox_env import BwrapCandidateEnvironment  # noqa: E402


class StubModel:
    """Scripted model: returns bash tool calls; records how many queries happened."""

    def __init__(self, commands):
        from minisweagent.models.litellm_model import LitellmModel
        self._fmt = LitellmModel.__new__(LitellmModel)
        self.commands = list(commands)
        self.queries = 0
        self.config = type("C", (), {"model_dump": lambda self, mode=None: {}})()

    def format_message(self, **kw):
        return dict(kw)

    def format_observation_messages(self, message, outputs, template_vars=None):
        return [{"role": "tool", "content": json.dumps(o), "tool_call_id": f"c{i}"} for i, o in enumerate(outputs)]

    context_window = 128000

    def get_template_vars(self, **kw):
        return {}

    def serialize(self):
        return {}

    def query(self, messages, **kw):
        self.queries += 1
        cmd = self.commands.pop(0) if self.commands else "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
        return {"role": "assistant", "content": "stub", "tool_calls": [{"id": f"c{self.queries}"}],
                "extra": {"actions": [{"command": cmd}], "response": {"usage": {
                    "prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050}}}}


def agent_cfg(path):
    cfg = dict(get_config_from_spec(builtin_config_dir / "mini.yaml").get("agent", {}))
    cfg.update(step_limit=0, cost_limit=0, output_path=path)
    return cfg


class Isolation(unittest.TestCase):
    def test_sandbox_cannot_see_secrets_verifier_or_history(self):
        with tempfile.TemporaryDirectory() as td:
            cand = Path(td) / "cand"
            cand.mkdir()
            secret_file = Path(td) / "host-verifier.py"
            secret_file.write_text("VERIFIER")
            os.environ["STAGE_E_TEST_API_KEY"] = os.environ.get("STAGE_E_TEST_API_KEY") or "dummy-not-a-real-key"
            env = BwrapCandidateEnvironment(cand)
            r = env.execute({"command": "env | grep -c STAGE_E_TEST_API_KEY; ls -a /work; "
                                        f"cat {secret_file} 2>&1; ls /workspace/stage-f-evidence 2>&1; "
                                        "ls /workspace 2>&1; echo probe > /work/probe.txt; cat /proc/self/environ | tr '\\0' '\\n' | grep -c STAGE_E"})
            out = r["output"]
            lines = out.splitlines()
            self.assertEqual(lines[0], "0", out)
            self.assertNotIn("VERIFIER", out)
            self.assertNotIn("indep", out)
            self.assertIn("No such file", out)
            self.assertEqual(lines[-1], "0", out)
            self.assertTrue((cand / "probe.txt").exists())

    def test_output_is_bounded(self):
        with tempfile.TemporaryDirectory() as td:
            env = BwrapCandidateEnvironment(Path(td))
            r = env.execute({"command": "seq 1 20000"})
            self.assertLess(len(r["output"]), 6000)
            self.assertGreater(r["extra"]["elidedChars"], 0)


class AuthorityBudgetReceipts(unittest.TestCase):
    def _control(self, td, **kw):
        return HostControl(Path(td) / "run", e_goal_id="g-test", **kw)

    def test_token_budget_stops_before_next_model_call(self):
        with tempfile.TemporaryDirectory() as td:
            c = self._control(td, max_total_tokens=2000, max_steps=18)
            stub = StubModel(["echo a", "echo b", "echo c", "echo d"])
            env = BwrapCandidateEnvironment(Path(td), gate=c.gate, on_action=c.record_action)
            agent = AtomicCheckpointAgent(GatedModel(stub, c), env, **agent_cfg(Path(td) / "traj.json"))
            res = agent.run("task")
            self.assertEqual(res.get("exit_status"), "GateStopped")
            self.assertEqual(stub.queries, 2)
            u = c.usage()
            self.assertEqual((u["promptTokens"], u["completionTokens"], u["totalTokens"]), (2000, 100, 2100))
            self.assertIn("total_token_budget_exhausted", c.state["stops"][-1]["reason"])

    def test_step_budget_stops(self):
        with tempfile.TemporaryDirectory() as td:
            c = self._control(td, max_total_tokens=10**9, max_steps=1)
            stub = StubModel(["echo a", "echo b"])
            env = BwrapCandidateEnvironment(Path(td), gate=c.gate, on_action=c.record_action)
            res = AtomicCheckpointAgent(GatedModel(stub, c), env, **agent_cfg(Path(td) / "traj.json")).run("t")
            self.assertEqual(res.get("exit_status"), "GateStopped")
            self.assertEqual(stub.queries, 1)

    def test_authority_pause_revoke_revise_stop_before_action(self):
        from miniswe_adapter import host_control
        for control_name in ("paused_by_authority", "revoked_by_authority", "revised"):
            with tempfile.TemporaryDirectory() as td:
                c = self._control(td)
                calls = {"model": 0, "exec": 0}
                orig = host_control.d_receipts.authorize_invocation

                def fake(*a, _c=control_name, **kw):
                    return {"allowed": _c == "revised", "control": _c, "reason": "test_" + _c}
                host_control.d_receipts.authorize_invocation = fake
                try:
                    stub = StubModel(["echo should-not-run"])
                    env = BwrapCandidateEnvironment(Path(td), gate=c.gate, on_action=c.record_action)
                    res = AtomicCheckpointAgent(GatedModel(stub, c), env, **agent_cfg(Path(td) / "t.json")).run("t")
                finally:
                    host_control.d_receipts.authorize_invocation = orig
                self.assertEqual(res.get("exit_status"), "GateStopped", control_name)
                self.assertEqual(stub.queries, 0, control_name)
                self.assertEqual(c.state["sandboxActions"], 0, control_name)

    def test_receipts_match_calls_and_cost_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            c = self._control(td, max_steps=3)
            stub = StubModel(["echo a", "echo b", "echo c", "echo d"])
            env = BwrapCandidateEnvironment(Path(td), gate=c.gate, on_action=c.record_action)
            AtomicCheckpointAgent(GatedModel(stub, c), env, **agent_cfg(Path(td) / "t.json")).run("t")
            rows = [json.loads(l) for l in (c.run_dir / "unified-receipts.jsonl").read_text().splitlines()]
            model_rows = [r for r in rows if r["kind"] == "miniswe_model_call"]
            self.assertEqual(len(model_rows), stub.queries)
            self.assertTrue(all(r["costUsd"] is None and r["costKnown"] is False for r in rows))
            db = sqlite3.connect(c.spans_db)
            for r in rows:
                got = db.execute("select actual_cost_usd from spans where span_id=?", (r["invocationId"],)).fetchone()
                self.assertIsNotNone(got, r["invocationId"])
                self.assertIsNone(got[0])
            self.assertEqual(c.state["cost"], "unknown")


class Resume(unittest.TestCase):
    def test_resume_continues_without_replaying_completed_steps(self):
        with tempfile.TemporaryDirectory() as td:
            traj = Path(td) / "traj.json"
            c = HostControl(Path(td) / "run", e_goal_id="g-r")
            stub = StubModel(["echo one >> log.txt", "echo two >> log.txt", "echo three >> log.txt"])
            env = BwrapCandidateEnvironment(Path(td), gate=c.gate, on_action=c.record_action)
            agent = AtomicCheckpointAgent(GatedModel(stub, c), env, **agent_cfg(traj))
            # simulate a crash after 2 completed steps by limiting steps through the gate
            c.max_steps = 2
            agent.run("task")
            saved = json.loads(traj.read_text())
            self.assertEqual(stub.queries, 2)
            self.assertEqual((Path(td) / "log.txt").read_text().split(), ["one", "two"])
            c2 = HostControl(Path(td) / "run", e_goal_id="g-r")
            c2.max_steps = 18
            stub2 = StubModel(["echo three >> log.txt"])
            env2 = BwrapCandidateEnvironment(Path(td), gate=c2.gate, on_action=c2.record_action)
            agent2 = AtomicCheckpointAgent(GatedModel(stub2, c2), env2, **agent_cfg(traj))
            continue_from_checkpoint(agent2, saved)
            self.assertEqual((Path(td) / "log.txt").read_text().split(), ["one", "two", "three"])
            self.assertEqual(stub2.queries, 2)  # third command + submit, no replay of steps 1-2
            self.assertEqual(agent2.messages[-1]["extra"]["exit_status"], "Submitted")
            # upstream n_calls also counts the gated (never sent) call at the stop, so it is not asserted


class Acceptance(unittest.TestCase):
    def test_size_gate_rejects_growing_legacy_file_even_if_functional_passes(self):
        with tempfile.TemporaryDirectory() as td:
            base, cand = Path(td) / "base", Path(td) / "cand"
            for d in (base, cand):
                (d / "backend").mkdir(parents=True)
                (d / "backend" / "big.py").write_text("x = 1\n" * 10)
            (cand / "backend" / "big.py").write_text("x = 1\n" * 12)
            ratchet = Path(td) / "ratchet.json"
            ratchet.write_text(json.dumps({"legacy_ceilings": {"backend/big.py": {"lines": 10, "bytes": 60}}}))
            res = host_acceptance.accept(base, cand, [{"id": "f", "command": "true"}], ratchet)
            self.assertTrue(res["functionalPassed"])
            self.assertFalse(res["sizeAndSafetyGate"]["passed"])
            self.assertFalse(res["passed"])
            self.assertTrue(res["candidateRevision"].startswith("cr-"))
            stale = host_acceptance.accept(base, cand, [{"id": "f", "command": "true"}], ratchet,
                                           expected_revision="cr-other")
            self.assertFalse(stale["revisionBindingOk"])

    def test_within_limits_passes(self):
        with tempfile.TemporaryDirectory() as td:
            base, cand = Path(td) / "base", Path(td) / "cand"
            base.mkdir(); cand.mkdir()
            (base / "a.py").write_text("a\n")
            (cand / "a.py").write_text("b\n")
            ratchet = Path(td) / "r.json"
            ratchet.write_text(json.dumps({"legacy_ceilings": {}}))
            res = host_acceptance.accept(base, cand, [{"id": "f", "command": "true"}], ratchet,
                                         expected_revision=host_acceptance.candidate_revision(cand))
            self.assertTrue(res["passed"], res)


if __name__ == "__main__":
    unittest.main()
