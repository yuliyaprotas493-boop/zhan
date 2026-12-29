"""Offline organization execution and final verdict gates."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from stage_g.org_runner import OrgRun
from stage_g.tests.test_stage_g import REG, seat


def worker(name, deps=None):
    return seat(name, deps=deps) | {"model_family": "deepseek"}


class Admission(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        src = root / "source"
        src.mkdir()
        (src / "file").write_text("original")
        self.runner = Mock(return_value={"returncode": 0, "exitStatus": "Submitted"})
        self.run = OrgRun(root, {"goal": "test", "sourceDir": str(src), "reviewRequired": True,
                                 "acceptanceChecks": [{"id": "exists", "command": "test -f file"}]},
                          seat_runner=self.runner, registry=REG)
        self.plan = {"seats": [worker("a")], "reviewer": {"model": "glm-5.3-flash"}}
        self.planner = self.mock_class("OrgPlanner")
        self.planner.plan.return_value = {"admission": {"ok": True, "plan": self.plan}}
        self.budget = self.mock_class("UnifiedBudget")
        self.budget.max_steps = self.budget.remaining_steps.return_value = 10
        self.budget.max_total_tokens = self.budget.remaining_tokens.return_value = 50000
        self.budget.record_seat_calls.return_value = []
        self.budget.summary.return_value = {}
        self.response = {"ok": True, "content": '{"verdict":"pass"}', "responseModel": "glm-5.3-flash",
                         "receipt": {"role": "reviewer", "model": "glm-5.3-flash",
                                     "forwarded": True, "httpStatus": 200}}
        self.budget.chat.return_value = self.response

    def mock_class(self, name):
        patcher = patch("stage_g.org_runner." + name)
        self.addCleanup(patcher.stop)
        return patcher.start().return_value

    def blocked(self):
        state = self.run.execute()
        self.assertFalse(state["passed"])
        self.assertEqual(state["status"], "execution_blocked", state["errors"])
        self.assertEqual(state["acceptance"], [])
        self.assertEqual(state["handoffs"], [])
        self.budget.chat.assert_not_called()
        self.planner.reorganize.assert_not_called()
        return state

    def test_invalid_proposals(self):
        for admission in [None, {}, {"ok": False, "stations": {"a": "id"}},
                          {"ok": True, "stations": {}}, {"ok": True, "stations": {"a": ""}}]:
            with self.subTest(admission=admission):
                g = self.run._genorg = Mock()
                g.return_value.apply_proposal.return_value = admission
                g.return_value.snapshot.return_value = {}
                self.blocked()
                g.return_value.activate.assert_not_called()
                self.runner.assert_not_called()

    def test_activation_requires_matching_active_station(self):
        for result in [None, {"ok": True, "state": "waiting", "station": "id"},
                       {"ok": False, "state": "active", "station": "id"},
                       {"ok": True, "state": "active", "station": "wrong"}]:
            with self.subTest(result=result):
                g = self.run._genorg = Mock()
                g.return_value.apply_proposal.return_value = {"ok": True, "stations": {"a": "id"}}
                g.return_value.activate.return_value = result
                g.return_value.snapshot.return_value = {}
                self.blocked()
                self.runner.assert_not_called()

    def test_missing_dependency(self):
        self.plan["seats"] = [worker("a", ["missing"])]
        self.blocked()
        self.runner.assert_not_called()

    def test_failed_worker_blocks_dependent(self):
        self.plan["seats"].append(worker("b", ["a"]))
        self.runner.return_value = {"returncode": 1}
        self.assertEqual(self.blocked()["seats"][-1]["reason"], "unmet_dependencies")
        self.runner.assert_called_once()

    def test_completion_failure_blocks_dependent(self):
        self.plan["seats"].append(worker("b", ["a"]))
        g = self.run._genorg()
        self.run._genorg = Mock(return_value=g)
        g.complete = Mock(return_value={"ok": False})
        self.blocked()
        self.runner.assert_called_once()

    def test_current_independent_review(self):
        state = self.run.execute()
        self.assertTrue(state["reviewPassed"], state["errors"])
        self.assertTrue(state["passed"])
        self.assertEqual(state["reviews"][0]["candidateRevision"], state["candidateRevision"])

    def rejected_review(self):
        state = self.run.execute()
        self.assertTrue(state["acceptance"][-1]["passed"])
        self.assertFalse(state["passed"])
        self.assertFalse(state["reviewPassed"])

    def test_missing_review(self):
        self.plan["reviewer"] = None
        self.rejected_review()
        self.budget.chat.assert_not_called()

    def test_same_family(self):
        self.plan["reviewer"] = {"model": "deepseek-v4-pro"}
        self.rejected_review()
        self.budget.chat.assert_not_called()

    def test_wrong_response_family(self):
        self.response["responseModel"] = "deepseek-v4-pro"
        self.rejected_review()

    def test_bad_receipt(self):
        self.response["receipt"]["forwarded"] = False
        self.rejected_review()

    def test_bad_verdict(self):
        self.response["content"] = 'REJECT. Example only: {"verdict":"pass"}'
        self.rejected_review()

    def test_failed_review(self):
        self.response["content"] = '{"verdict":"fail"}'
        self.rejected_review()

    def test_review_exception(self):
        self.budget.chat.side_effect = RuntimeError("mock failure")
        self.rejected_review()

    def test_advisory_legacy(self):
        self.run.review_required = self.run.state["reviewRequired"] = False
        self.response["content"] = '{"verdict":"fail"}'
        self.assertTrue(self.run.execute()["passed"])

    def test_stale_candidate(self):
        def mutate(*args, **kwargs):
            (self.run.dir / "candidate" / "file").write_text("after acceptance")
            return self.response
        self.budget.chat.side_effect = mutate
        self.rejected_review()

    def test_missing_artifact(self):
        def remove(*args, **kwargs):
            store = self.run.store
            (store.dir / store.list()[0]["sha256"]).unlink()
            return self.response
        self.budget.chat.side_effect = remove
        state = self.run.execute()
        self.assertFalse(state["artifactIntegrity"]["ok"])
        self.assertFalse(state["passed"])

    def test_prior_review_cannot_pass_new_generation(self):
        self.planner.reorganize.return_value = {
            "admission": {"ok": True, "plan": {"seats": [worker("b")]}}, "decision": "retry"}
        from stage_g.org_runner import accept

        def acceptance(*args):
            result = accept(*args)
            if not self.run.state["acceptance"]:
                result["passed"] = False
            return result
        with patch("stage_g.org_runner.accept", side_effect=acceptance):
            self.rejected_review()
        self.assertEqual(len(self.run.state["reviews"]), 1)
        self.assertEqual(len(self.run.state["acceptance"]), 2)
