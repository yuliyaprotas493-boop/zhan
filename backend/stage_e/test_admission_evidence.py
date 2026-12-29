"""Admission evidence at the public project and member boundaries, with real Rust invocations."""
from unittest import TestCase
from unittest.mock import patch

from . import test_resource_refusal as runtime
from .member_activity import member_activity
from .project_intent import HANDOVER
from .reconcile import recover_after_restart


class AdmissionEvidence(TestCase):
    def setUp(self):
        self.case = runtime.ResourceRefusal()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def view(self):
        return self.case.host.view(self.case.gid)

    def assert_counts(self, expected):
        view = self.view()
        self.assertEqual(view["runtime"]["receiptCount"], len(expected))
        self.assertEqual(view["executionFacts"]["receiptCount"], len(expected))
        self.assertCountEqual([x["invocationId"] for x in view["runtime"]["receipts"]], expected)

    def assert_uncertain(self, rec):
        t = self.case
        view = self.view()
        self.assertIn("核对", view["statusLabel"])
        self.assertNotIn("本机资源不足", view["statusLabel"])
        self.assertNotIn("未计执行步", view["verdictLabel"])
        self.assertNotIn("零费用", view["costLabel"])
        self.assertFalse(view["cost"]["known"])
        self.assertFalse(view["projectDelivery"]["verified"])
        profile = member_activity(t.host, rec["member_id"])
        row, = profile["history"] + profile["current"]
        self.assertIsNone(row["steps"])
        self.assertIsNone(profile["steps"])
        self.assertEqual(row["receipts"], 0)

    def reopen(self):
        t = self.case
        before = t.invocations.copy()
        attempts = t.wb.meta(t.gid)["attempts"]
        t.host.close()
        t.open()
        recover_after_restart(t.wb)
        t.host.auto_flow.tick()
        self.assertEqual(t.host.submit_text(HANDOVER, request_id="queue")["id"], t.gid)
        t.host.auto_flow.tick()
        self.assertEqual(t.invocations, before)
        self.assertEqual(t.wb.meta(t.gid)["attempts"], attempts)

    def test_no_phantom_execution_in_task_or_member_view(self):
        t = self.case
        meta = t.queue("deny")
        rec, = meta["delegation"]["history"]
        t.assert_rejected(rec)
        self.assert_counts([])
        view = self.view()
        self.assertIn("本机资源不足", view["statusLabel"])
        self.assertIn("不会自动重试", view["projectDelivery"]["stopReason"])
        self.assertIn("未开工", view["costLabel"])
        self.assertIn("0 步", view["costLabel"])
        self.assertNotIn("本机执行", view["costLabel"])
        row, = member_activity(t.host, rec["member_id"])["history"]
        self.assertEqual((row["receipts"], row["steps"]), (0, 0))
        self.reopen()
        self.assert_counts([])

    def test_unknown_placeholder_counts_as_pending_only_after_restart(self):
        t = self.case
        meta = t.queue("lost")
        rec, = meta["delegation"]["history"]
        self.assertEqual(rec["receiver"]["status"], "unknown")
        for cycle in range(2):
            if cycle:
                self.reopen()
            self.assert_counts([])
            view = self.view()
            self.assertEqual(view["status"], "needs_reconcile")
            self.assertIn("不会自动重做", view["projectDelivery"]["stopReason"])
            self.assertEqual(view["executionFacts"]["pending"], 1)
            self.assertIsNone(view["executionFacts"]["firstInvocation"])
            self.assertFalse(view["cost"]["known"])
            self.assertEqual(t.budget(rec)["state"], "held")
            self.assertFalse(view["projectDelivery"]["verified"])

    def test_sibling_is_still_an_execution(self):
        t = self.case
        (t.src / "two").write_bytes(b"second")
        meta = t.queue("allow", "deny")
        good, = [r for r in meta["delegation"]["history"] if r["receiver"]["status"] == "succeeded"]
        self.assert_counts([good["invocation_id"]])
        self.assertNotIn("未开工", self.view()["costLabel"])
        self.assertEqual(self.view()["projectDelivery"]["work"]["checked"], 1)
        self.reopen()
        self.assert_counts([good["invocation_id"]])

    def lose_proof(self):
        t = self.case
        meta = t.queue("deny")
        rec, = meta["delegation"]["history"]
        t.assert_rejected(rec)
        saved = t.host.resolve(rec["receiver"]["refusalReceipt"])
        (t.root / "records" / saved["raw"]["refusal_ref"]).unlink()
        return rec

    def test_missing_durable_proof_withdraws_zero_cost_claim(self):
        rec = self.lose_proof()
        self.assert_uncertain(rec)
        self.reopen()
        self.assert_uncertain(rec)

    def test_missing_durable_proof_does_not_break_member_page(self):
        rec = self.lose_proof()
        profile = member_activity(self.case.host, rec["member_id"])
        self.assertIsNone(profile["steps"])

    def test_control_return_failure_blocks_without_replaying_settlement(self):
        t = self.case
        t.open()
        t.actions.append("deny")
        t.gid = t.host.submit_text(HANDOVER, request_id="queue")["id"]
        with patch.object(t.db, "return_control", side_effect=OSError("return interrupted")) as release:
            t.host.auto_flow.tick()
        release.assert_called_once()
        rec, = t.wb.meta(t.gid)["delegation"]["history"]
        self.assertFalse(rec["settled"])
        self.assertEqual(rec["receiver"]["status"], "unknown")
        # B completed before C was interrupted. The combined result must stay pending.
        prior = t.budget(rec)
        self.assertEqual(prior["state"], "settled")
        self.assert_uncertain(rec)
        self.reopen()
        self.assertEqual(t.budget(rec), prior)
        self.assert_uncertain(rec)

    def test_cannot_publish_proof_keeps_budget_held(self):
        t = self.case
        t.open()
        t.actions.append("deny")
        t.gid = t.host.submit_text(HANDOVER, request_id="queue")["id"]
        store = t.host.store

        def interrupted(kind, content):
            if kind == "admission_refusal":
                raise OSError("write interrupted")
            return store(kind, content)

        with patch.object(t.host, "store", interrupted):
            t.host.auto_flow.tick()
        rec, = t.wb.meta(t.gid)["delegation"]["history"]
        self.assertEqual(t.invocations, [(rec["invocation_id"], 5, "resource_rejected")])
        self.assertEqual(t.budget(rec)["state"], "held")
        self.assert_uncertain(rec)
        self.reopen()
        self.assertEqual(t.budget(rec)["state"], "held")
        self.assert_uncertain(rec)
