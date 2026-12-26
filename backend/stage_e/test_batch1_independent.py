"""Held-out local effects, recovery, and evidence checks. No model routes."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_e import execution, routes
from stage_e.orchestrator import Workbench
from stage_e.planner import local_planner


def one_write(text, gid):
    plan = local_planner(text, gid)
    plan["proposal"]["units"] = plan["proposal"]["units"][:1]
    plan["proposal"]["units"][0].update(acceptance=["acceptance"], produces=["goal.txt"])
    plan["deliverable"] = f"work/{gid}/goal.txt"
    return plan


class Independent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for mock in [patch.dict(os.environ, GENAI_SPANS_DB=str(self.root / "db")),
                     patch("stage_e.model_select.resolve_route", return_value=(None, {"reason": "offline"}))]:
            mock.start()
            self.addCleanup(mock.stop)
        self.body = dict(text="整理本周工作清单", requestId="holdout.1")

    def submit(self):
        return routes.post(Workbench(self.root, one_write), "/api/stage-e/goals", self.body)

    def test_current_artifact(self):
        with patch.object(execution, "invoke", wraps=execution.invoke) as send:
            code, v, _ = self.submit()
            self.assertEqual(code, 200)
            self.assertTrue(v["task_passed"], v["taskVerdict"])
            gid = v["id"]
            self.assertEqual(self.submit()[1]["id"], gid)
            path = self.root / gid / "files" / "work" / gid / "goal.txt"
            self.assertEqual(path.read_text(), self.body["text"])
            path.write_text("与回执不符")
            current = self.submit()[1]
            self.assertEqual(send.call_count, 1)
            self.assertFalse(current["task_passed"])
            self.assertFalse(current["integrity_passed"])

    def test_lost_ack_before_first_seal(self):
        invoke = execution.invoke

        def lost(*args):
            self.assertEqual(invoke(*args)["status"], "succeeded")
            raise RuntimeError("lost ack")

        with patch.object(execution, "invoke", side_effect=lost) as send:
            self.assertIn(self.submit()[0], (409, 500))
            wb = Workbench(self.root, one_write)
            gid = wb.list_goals()[0]["id"]
            status, view, _ = self.submit()
            if status == 200:
                with self.subTest("not settled"):
                    self.assertGreater(view["executionFacts"]["pending"], 0)
            else:
                self.assertEqual(status, 409)
            result = routes.post(wb, f"/api/stage-e/workspaces/{gid}/handoff", {})
            self.assertIn(result[0], (200, 409), result[1])
            self.assertEqual(send.call_count, 1)

    def test_second_server_during_first_dispatch(self):
        from stage_e.reconcile import recover_after_restart
        invoke = execution.invoke
        observed = {}

        def dispatch(*args):
            second = Workbench(self.root, one_write)
            gid = second.list_goals()[0]["id"]
            observed["repeat"] = self.submit()[0]
            observed["recovered"] = recover_after_restart(second)
            observed["handoff"] = routes.post(second, f"/api/stage-e/workspaces/{gid}/handoff", {})[0]
            return invoke(*args)

        with patch.object(execution, "invoke", side_effect=dispatch) as send:
            result = self.submit()
            self.assertEqual(send.call_count, 1)
            self.assertEqual(observed, {"repeat": 409, "recovered": [], "handoff": 409})
            self.assertEqual(result[0], 200)
            self.assertTrue(result[1]["task_passed"])

    def test_replay_prior_receipt(self):
        prior = self.submit()[1]
        self.assertTrue(prior["task_passed"])
        self.body["requestId"] = "holdout.2"
        invoke = execution.invoke

        def wrong_receipt(*args):
            receipt = invoke(*args)
            receipt["invocationId"] = prior["executionFacts"]["firstInvocation"]
            return receipt

        with patch.object(execution, "invoke", side_effect=wrong_receipt) as send:
            status, current, _ = self.submit()
            self.assertEqual(send.call_count, 1)
            if status == 200:
                self.assertFalse(current["task_passed"])
                self.assertIsNone(current["executionFacts"]["firstAction"])
            else:
                self.assertEqual(status, 409)
