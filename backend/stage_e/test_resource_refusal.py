"""Real Rust admission failures across the project queue, budget and member ports."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from unittest import TestCase
from unittest.mock import patch

from . import execution
from .auto_flow import AutoFlow
from .batch2_dispatch import call
from .local_project import open_project
from .org_bridge import restore_lease
from .project_intent import DUPLICATES, HANDOVER, OBJECTIVE
from .reconcile import recover_after_restart


class ResourceRefusal(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root, self.src = base / "work", base / "project"
        self.src.mkdir()
        (self.src / "one").write_bytes(b"first")
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(base / "spans.sqlite3"),
                                    STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.actions = []
        self.invocations = []
        lock, run = Lock(), subprocess.run

        def invoke(args, *a, **kw):
            if list(args[:2]) != [str(execution.RUNTIME_BIN), "invoke"]:
                return run(args, *a, **kw)
            with lock:
                action = self.actions.pop(0) if self.actions else "allow"
            inv = json.loads(kw["input"])["invocationId"]
            state = Path(args[args.index("--state-dir") + 1])
            started = state / "started" / inv
            if action == "foreign":
                # A real refusal issued for a different invocation cannot settle this one.
                request = json.loads(kw["input"])
                request["invocationId"] = "other-" + inv
                body = json.dumps(request)
                kw["input"] = body if isinstance(kw["input"], str) else body.encode()
            if action == "started":
                started.parent.mkdir(exist_ok=True)
                started.write_text("1")
            if action != "allow":
                args = [*args, "--max-concurrent", "0"]
            result = run(args, *a, **kw)
            reply = json.loads(result.stdout)
            self.invocations.append((reply["invocationId"], result.returncode, reply["status"]))
            # Disrupt the channel or the local state, never synthesize a receipt.
            if action == "lost":
                result.stdout = result.stdout[:0]
            elif action == "conflict":
                started.write_text("1")
            return result

        self.enterContext(patch.object(subprocess, "run", invoke))
        self.host = None
        self.addCleanup(lambda: self.host and self.host.close())

    def open(self):
        self.host = open_project(self.root, self.src, OBJECTIVE, duplicates=True, handover_check=True)
        self.host.approved_objective = OBJECTIVE
        self.host.confirm_plan = False
        self.host.auto_flow = AutoFlow(self.host, lambda event: None)
        self.wb = self.host.workbench
        self.db = self.host.ports["C"].target.registry(self.host.scope["org_id"])

    def queue(self, *actions):
        self.open()
        self.actions.extend(actions)
        view = self.host.submit_text(HANDOVER, request_id="queue")
        self.gid = view["id"]
        self.assertEqual(view["status"], "running")
        self.assertFalse(self.invocations)
        self.host.auto_flow.tick()
        return self.wb.meta(self.gid)

    def budget(self, rec):
        key = self.host.key(restore_lease(rec).appointment.ticket)
        return call(self.host.ports, key, "B", "lookup")

    def assert_rejected(self, rec):
        self.assertIn((rec["invocation_id"], 5, "resource_rejected"), self.invocations)
        result = rec["receiver"]
        self.assertEqual((result["status"], result["reason"]), ("failed", "RESOURCE_REJECTED"))
        self.assertIsNot(result.get("startConfirmed"), True)
        self.assertIsNot(result.get("retryable"), True)
        self.assertFalse(result.get("artifacts"))
        self.assertTrue(rec["settled"])
        self.assertNotIn("bundle", rec)
        row = self.budget(rec)
        self.assertEqual(row["state"], "settled")
        self.assertEqual(row["usage"], [dict(pool_id="execution", unit="steps", amount=0)])
        pid, gid, uid = self.host.scope["project_id"], rec["goal_id"], rec["unit_id"]
        self.assertIsNone(self.db.current_controller(pid, gid, uid))
        facts = self.db.task_facts(pid, gid, unit_ref=uid)
        self.assertTrue({"first_action", "receipt", "attempt"}.isdisjoint(f["event_type"] for f in facts))

    def assert_stopped(self, meta, status):
        self.assertEqual(meta["status"], status)
        self.assertFalse(meta["modelCalls"])
        self.assertFalse((self.wb.gdir(self.gid) / "acceptance.json").exists())
        view = self.host.view(self.gid)
        self.assertFalse(view["deliverable"]["present"])
        self.assertFalse(view["task_passed"])
        if status=="blocked":
            self.assertIn("本机资源不足",view["statusLabel"])
            self.assertIn("未计执行步",view["verdictLabel"])
            self.assertNotIn("progress",view["projectDelivery"])
        else:
            self.assertNotIn("本机资源不足",view["statusLabel"])
        before = self.invocations.copy()
        self.host.close()
        self.open()
        recover_after_restart(self.wb)
        self.host.auto_flow.tick()
        again = self.host.submit_text(HANDOVER, request_id="queue")
        self.assertEqual((again["id"], again["status"]), (self.gid, status))
        self.host.auto_flow.tick()
        self.assertEqual(self.invocations, before)
        self.assertEqual(self.wb.meta(self.gid)["attempts"], meta["attempts"])

    def test_denial_returns_control_without_execution(self):
        meta = self.queue("deny")
        rec, = meta["delegation"]["history"]
        self.assert_rejected(rec)
        self.assertFalse(meta["delegation"]["pending"])
        self.assertFalse(list(self.host.root.glob("units/*/runtime/receipts/*.json")))
        self.assert_stopped(meta, "blocked")
        self.assert_rejected(self.wb.meta(self.gid)["delegation"]["history"][0])

    def test_sibling_success_stays_charged_without_publishing_report(self):
        (self.src / "two").write_bytes(b"second")
        meta = self.queue("allow", "deny")
        good, bad = sorted(meta["delegation"]["history"], key=lambda r: r["receiver"]["status"] != "succeeded")
        self.assert_rejected(bad)
        self.assertIn((good["invocation_id"], 0, "succeeded"), self.invocations)
        self.assertTrue(good["settled"])
        self.assertEqual(self.budget(good)["usage"], [dict(pool_id="execution", unit="steps", amount=1)])
        self.assertEqual(len(list(self.host.root.glob("units/*/runtime/receipts/*.json"))), 1)
        self.assertNotIn("index", meta["attempts"])
        self.assert_stopped(meta, "blocked")

    def test_separate_authorized_order_can_use_the_only_step(self):
        self.open()
        # Constrain the test grant before either order, keeping the real B ledger.
        caps = self.host.ports["B"].target.deps["resource_caps"]
        with patch.dict(caps, {("execution", "steps"): 1}):
            self.actions.append("deny")
            first = self.host.submit_text(OBJECTIVE, request_id="first")
            rec, = self.wb.meta(first["id"])["delegation"]["history"]
            self.assert_rejected(rec)
            second = self.host.submit_text(DUPLICATES, request_id="second")
        self.assertEqual(second["status"], "awaiting_review")
        self.assertNotEqual(first["id"], second["id"])
        next_rec, = self.wb.meta(second["id"])["delegation"]["history"]
        self.assertEqual(self.budget(next_rec)["usage"], [dict(pool_id="execution", unit="steps", amount=1)])
        self.assertEqual([status for _, _, status in self.invocations], ["resource_rejected", "succeeded"])
        self.assert_rejected(rec)

    def assert_ambiguous(self, action, code=5, status="resource_rejected"):
        meta = self.queue(action)
        rec, = meta["delegation"]["history"]
        prefix = "other-" if action == "foreign" else ""
        self.assertEqual(self.invocations, [(prefix + rec["invocation_id"], code, status)])
        self.assertEqual(rec["receiver"]["status"], "unknown")
        self.assertFalse(rec["settled"])
        self.assertEqual(self.budget(rec)["state"], "held")
        self.assertIsNotNone(self.db.current_controller(self.host.scope["project_id"], self.gid, rec["unit_id"]))
        self.assert_stopped(meta, "needs_reconcile")
        self.assertEqual(self.budget(rec)["state"], "held")

    def test_lost_stdout_keeps_hold(self):
        self.assert_ambiguous("lost")

    def test_preexisting_start_is_unknown_even_with_zero_capacity(self):
        self.assert_ambiguous("started", 7, "unknown")

    def test_conflicting_start_disqualifies_refusal(self):
        self.assert_ambiguous("conflict")

    def test_refusal_for_a_different_invocation_is_not_proof(self):
        self.assert_ambiguous("foreign")
