"""Local fixtures exercise review transitions only. No external approval."""
from unittest import TestCase
from unittest.mock import patch

from . import routes, test_project_host


class ProjectControls(TestCase):
    def setUp(self):
        self.case = case = test_project_host.Project()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.inventory(2, 2)
        self.view = case.core.submit(case.ref, request_id="controls")
        self.gid = self.view["id"]
        self.path = routes.PREFIX + "/workspaces/" + self.gid

    def post(self, op, body=None, expected=200):
        code, data, _ = routes.post(self.case.wb, self.path + "/" + op, {} if body is None else body)
        self.assertEqual(code, expected, data)
        return data

    def test_pause_resume_and_revoke(self):
        case = self.case
        original = {p: p.read_bytes() for p in case.raw()}
        self.assertEqual(self.view["statusLabel"], "等待独立审核")
        self.assertEqual(self.view["executionFacts"]["pending"], 2)
        self.post("action", {"action": "replan"}, 409)
        self.post("action", {"action": "pause", "proposal": {}}, 409)
        self.assertTrue(self.post("action", {"action": "pause"})["paused"])
        self.assertTrue(self.post("handoff")["paused"])
        self.assertEqual(self.post("action", {"action": "resume"})["status"], "awaiting_review")
        self.post("action", {"action": "resume"}, 409)
        case.core.authorize_plan = lambda *_: False
        self.post("action", {"action": "pause"}, 403)
        self.assertEqual({p: p.read_bytes() for p in case.raw()}, original)

    def test_lost_recheck_invalidates_both_views(self):
        self.assertTrue(self.post("verify")["integrity_passed"])
        with patch("stage_e.handoff.verify_mod.verify", side_effect=OSError("offline")):
            self.post("verify", expected=503)
        for suffix in ("", "/verify"):
            self.assertFalse(routes.get(self.case.wb, self.path + suffix)[1]["integrity_passed"])
        self.assertTrue(self.post("verify")["integrity_passed"])

    def test_withdrawal_during_submission_hides_result(self):
        case = self.case
        def withdraw(*_):
            case.core.authorize_plan = lambda *_: False
        case.core.review_for = withdraw
        result = routes.post(case.wb, routes.PREFIX + "/goals",
                             dict(projectPlanRef=case.ref, requestId="different-order"))
        self.assertEqual(result[0], 403)
        self.assertEqual(set(result[1]), {"error"})

    def test_reviewed_index_and_withdrawal(self):
        case = self.case
        case.signed = True  # Existing synthetic review lookup, never a product signature.
        view = self.post("advance")
        self.assertEqual(view["status"], "completed")
        self.assertTrue(view["deliverable"]["present"])
        index = case.wb.gdir(self.gid) / "files" / "work" / self.gid / "SHA256SUMS"
        self.assertEqual(view["deliverable"]["text"], index.read_text())
        self.assertIn("尚无用户签收", view["executionFacts"]["acceptance"])
        self.assertEqual(self.post("verify")["verdict"], "PASS")
        case.signed = False
        self.assertFalse(self.post("verify")["task_passed"])
        self.assertFalse(case.core.view(self.gid)["deliverable"]["present"])
        case.signed = True
        self.assertEqual(self.post("verify")["verdict"], "PASS")
        with patch("stage_e.handoff.verify_mod.verify", side_effect=OSError("offline")):
            self.post("verify", expected=503)
        self.assertFalse(case.core.view(self.gid)["deliverable"]["present"])
        self.assertFalse(case.core.view(self.gid)["integrity_passed"])
        self.assertFalse(routes.get(case.wb, self.path + "/verify")[1]["task_passed"])
        with patch.object(case.core, "accounted", return_value=False):
            self.assertFalse(self.post("verify")["task_passed"])
        self.assertFalse(case.core.view(self.gid)["task_passed"])
        self.assertEqual(len(case.raw()), 3)
