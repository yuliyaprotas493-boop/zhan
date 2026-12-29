"""Owner acceptance on temporary project orders. Reviews use only the existing offline fixture."""
import os
from unittest import TestCase
from unittest.mock import patch

from . import routes, test_project_host


class ProjectAcceptance(TestCase):
    def setUp(self):
        self.case = c = test_project_host.Project()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.enterContext(patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="",
                                    GENAI_SPANS_DB=str(c.root / "spans.sqlite3"),
                                    CONSOLE_DATA_DIR=str(c.root / "data")))
        c.inventory(2, 2)
        code, draft, _ = routes.post(c.wb, routes.PREFIX + "/goals",
                                     {"projectPlanRef": c.ref, "requestId": "acceptance-test"})
        self.assertEqual(code, 200, draft)
        self.assertEqual(draft["status"], "awaiting_review")
        self.gid = draft["id"]
        self.path = routes.PREFIX + "/workspaces/" + self.gid
        self.draft = draft["capsuleIntegrity"]
        self.initial = draft["executionFacts"]["acceptance"]

    def post(self, operation, body=None, expected=(200,)):
        code, result, _ = routes.post(self.case.wb, self.path + "/" + operation, {} if body is None else body)
        self.assertIn(code, expected, (operation, result))
        return result

    def complete(self):
        self.case.signed = True  # Existing synthetic review lookup, no external signing.
        view = self.post("advance")
        self.assertEqual(view["status"], "completed")
        self.assertNotEqual(view["capsuleIntegrity"], self.draft)
        self.assertEqual(view["executionFacts"]["acceptance"], self.initial)
        return {"capsuleSha256": view["capsuleIntegrity"]}

    def verify(self):
        report = self.post("verify")
        self.assertEqual(report["verdict"], "PASS")
        self.assertIs(report["task_passed"], True)
        self.assertIs(report["integrity_passed"], True)

    def evidence(self):
        c = self.case
        meta = c.wb.meta(self.gid)
        self.assertFalse(meta["modelCalls"])
        self.assertEqual(len(c.raw()), 3)
        return (meta["attempts"], meta["delegation"]["history"],
                {p: p.read_bytes() for p in c.raw()})

    def test_pending_or_unverified_or_stale_capsule_cannot_be_accepted(self):
        stale = {"capsuleSha256": self.draft}
        self.assertIs(self.post("verify")["task_passed"], False)
        self.post("accept", stale, (403, 409))
        current = self.complete()
        original = self.evidence()
        self.post("accept", current, (403, 409))
        self.verify()
        for body in ({}, dict(current, reviewed=True), stale):
            self.post("accept", body, (400, 403, 409))
        self.assertEqual(self.case.core.view(self.gid)["executionFacts"]["acceptance"], self.initial)
        self.assertEqual(self.evidence(), original)

    def test_handoff_requires_verification_of_new_capsule(self):
        old = self.complete()
        self.verify()
        view = self.post("handoff")
        current = {"capsuleSha256": view["capsuleIntegrity"]}
        self.assertNotEqual(old, current)
        self.post("accept", old, (403, 409))
        self.post("accept", current, (403, 409))
        self.verify()
        self.assertNotEqual(self.post("accept", current)["executionFacts"]["acceptance"], self.initial)

    def test_replay_after_reopen_and_withdrawal(self):
        c = self.case
        body = self.complete()
        self.verify()
        original = self.evidence()
        with patch.object(c.core, "authorize_plan", return_value=False):
            self.post("accept", body, (403,))
        self.assertEqual(c.core.view(self.gid)["executionFacts"]["acceptance"], self.initial)
        view = self.post("accept", body)
        self.assertEqual(view["id"], self.gid)
        accepted = view["executionFacts"]["acceptance"]
        self.assertNotEqual(accepted, self.initial)
        self.assertIn("签收", accepted)
        receipt = c.wb.gdir(self.gid) / "acceptance.json"
        persisted = receipt.read_bytes()
        self.assertIs(view["projectDelivery"]["accepted"], True)
        saved = c.wb.meta(self.gid)
        c.core.close()
        c.open()
        self.assertEqual(c.core.view(self.gid)["executionFacts"]["acceptance"], accepted)
        again = self.post("accept", body)
        self.assertEqual(again["executionFacts"]["acceptance"], accepted)
        self.assertEqual(c.wb.meta(self.gid), saved)
        self.assertEqual(receipt.read_bytes(), persisted)
        c.core.authorize_plan = lambda *_: False
        self.post("accept", body, (403,))
        self.assertEqual(self.evidence(), original)

    def test_failed_recheck_or_changed_delivery_blocks_acceptance(self):
        c = self.case
        body = self.complete()
        self.verify()
        original = self.evidence()
        c.signed = False
        self.assertIs(self.post("verify")["task_passed"], False)
        c.signed = True
        self.post("accept", body, (403, 409))
        self.verify()
        index = c.wb.gdir(self.gid) / "files" / "work" / self.gid / "SHA256SUMS"
        data = index.read_bytes()
        index.write_bytes(data[::-1])
        self.post("accept", body, (403, 409))
        self.assertEqual(index.read_bytes(), data[::-1])
        self.assertEqual(c.core.view(self.gid)["executionFacts"]["acceptance"], self.initial)
        self.assertEqual(self.evidence(), original)
