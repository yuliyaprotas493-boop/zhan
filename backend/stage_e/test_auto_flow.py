"""No live models, private review material or signatures. Real local Rust/SQLite jobs."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from .auto_flow import AutoFlow
from .local_project import open_project
from .request_identity import command


class AutoFlowTests(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="",
                                    GENAI_SPANS_DB=str(self.base / "ledger.sqlite3")))
        self.events = []

    def submit(self, *, trusted=True):
        src = self.base / "project"
        src.mkdir()
        (src / "a").write_bytes(b"first")
        (src / "b").write_bytes(b"second")
        text = "生成文件摘要清单"
        host = self.host = open_project(self.base / "work", src, text)
        self.addCleanup(lambda: self.host.close())
        if trusted:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            # Retain only a public key. Positive signature checks need a real reviewer.
            key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
            host.trusted_reviewer = dict(member="test-only", instance="test-only",
                                          family="test-only", public_key=key.hex())
        self.flow = AutoFlow(host, self.events.append)
        view = host.submit_text(text, request_id="auto")
        self.assertEqual(view["status"], "awaiting_review")
        self.gid = view["id"]
        self.wb = host.workbench
        self.folder = self.wb.gdir(self.gid)
        self.raw = self.receipts()
        self.assertEqual(len(self.raw), 2)
        self.requests = list((host.root / "review-requests").glob("*.json"))
        self.assertEqual(len(self.requests), 2 if trusted else 0)

    def receipts(self):
        return {p: p.read_bytes() for p in self.host.root.glob("units/*/runtime/receipts/*.json")}

    def assert_idle(self):
        before = self.wb.meta(self.gid)
        with patch.object(self.wb, "advance", wraps=self.wb.advance) as advance:
            for _ in range(2):
                self.flow.tick()
            advance.assert_not_called()
        self.assertEqual(self.wb.meta(self.gid), before)
        self.assertEqual(self.receipts(), self.raw)
        self.assertFalse((self.folder / "acceptance.json").exists())
        self.assertFalse((self.folder / "files" / "work" / self.gid / "SHA256SUMS").exists())
        self.assertNotIn(str(self.base), json.dumps(self.events))

    def test_no_trusted_reviewer(self):
        self.submit(trusted=False)
        self.assert_idle()

    def test_restart_no_signatures(self):
        self.submit()
        self.assert_idle()
        reviewer = self.host.trusted_reviewer
        self.host.close()
        self.host = open_project(self.base / "work", self.base / "project", "生成文件摘要清单")
        self.host.trusted_reviewer = reviewer
        self.wb = self.host.workbench
        self.flow = AutoFlow(self.host, self.events.append)
        self.assert_idle()

    def test_unrelated_truncated_and_invalid_signature_files(self):
        self.submit()
        self.flow.tick()
        (self.requests[0].parent / ("0" * 64 + ".sig")).write_bytes(bytes(64))
        self.assert_idle()
        for corruption in (b"partial", bytes(64)):
            for request in self.requests:
                request.with_suffix(".sig").write_bytes(corruption)
            self.assert_idle()

    def test_paused(self):
        self.submit()
        self.assertTrue(self.host.control(self.gid, "pause")["paused"])
        for request in self.requests:
            request.with_suffix(".sig").write_bytes(bytes(64))
        self.assert_idle()

    def test_revoked(self):
        self.submit()
        (self.base / "work" / "REVOKED").touch()
        for request in self.requests:
            request.with_suffix(".sig").write_bytes(bytes(64))
        self.assert_idle()
        self.assertNotIn(self.gid, json.dumps(self.events))

    def test_busy_workspace(self):
        self.submit()
        with command(self.wb, self.gid):
            self.assert_idle()

    def completed_fixture(self):
        # Existing synthetic gate fixture isolates post-completion behavior.
        # This test provides no evidence of a real independent sign-off.
        from . import test_project_host
        case = test_project_host.Project()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.signed = True
        case.inventory(2, 2)
        view = case.core.submit(case.ref, request_id="post-completion")
        self.assertEqual(view["status"], "completed")
        gid = view["id"]
        directory = case.wb.gdir(gid)
        report_path = directory / "verification-report.json"
        raw = {p: p.read_bytes() for p in case.raw()}
        return case, view, report_path, raw

    def test_completed_fixture_is_verified_without_owner_action(self):
        case, view, report_path, raw = self.completed_fixture()
        directory, gid = report_path.parent, view["id"]
        flow = case.core.auto_flow = AutoFlow(case.core, self.events.append)
        flow.tick()
        report = json.loads(report_path.read_bytes())
        self.assertEqual(report["verifiedCapsule"], view["capsuleIntegrity"])
        self.assertEqual(report["verdict"], "PASS")
        self.assertIs(report.get("automaticDeliveryCheck"), True)
        self.assertIsNot(report.get("ownerRequested"), True)
        self.assertFalse((directory / "acceptance.json").exists())
        state = case.core.view(gid)["projectDelivery"]
        self.assertTrue(state["verified"])
        self.assertFalse(state["accepted"])
        self.assertEqual({p: p.read_bytes() for p in case.raw()}, raw)

    def test_restart_after_verify_before_marking_report_origin(self):
        from .handoff import independent_verify
        case, view, path, _ = self.completed_fixture()
        gid = view["id"]
        # Exact disk boundary after independent_verify returned, before
        # automaticDeliveryCheck could be persisted by the lost process.
        independent_verify(case.wb, gid)
        partial = json.loads(path.read_bytes())
        self.assertEqual(partial["verdict"], "PASS")
        self.assertNotIn("automaticDeliveryCheck", partial)
        flow = case.core.auto_flow = AutoFlow(case.core, self.events.append)
        with patch("stage_e.handoff.independent_verify", wraps=independent_verify) as check:
            flow.tick()
            check.assert_called_once()
            AutoFlow(case.core, self.events.append).tick()
            check.assert_called_once()
        self.assertTrue(case.core.view(gid)["projectDelivery"]["verified"])
        self.assertFalse((path.parent / "acceptance.json").exists())

    def test_temporary_receipt_loss_rechecks_only_the_same_completed_goal(self):
        from .handoff import independent_verify
        case,view,path,raw=self.completed_fixture()
        gid=view["id"]
        with patch("stage_e.project_verification.evidence_current",side_effect=OSError("offline")):
            independent_verify(case.wb,gid,automatic=True)
        broken=json.loads(path.read_bytes())
        self.assertEqual(broken["verdict"],"PASS")
        self.assertFalse(broken["task_passed"] or broken["integrity_passed"])
        self.assertEqual(broken["taskVerdict"]["reasons"],["project_evidence_unavailable"])
        flow=case.core.auto_flow=AutoFlow(case.core,self.events.append)
        state=case.core.view(gid)["projectDelivery"]
        self.assertTrue(state["checkFailed"] and state["attention"])
        self.assertFalse(state["verified"])
        with patch("stage_e.project_verification.evidence_current",side_effect=OSError("offline")), \
             patch("stage_e.handoff.independent_verify",wraps=independent_verify) as check:
            flow.tick()
            flow.seen.clear()
            flow.tick()
            check.assert_called_once()
        self.assertFalse(case.core.view(gid)["projectDelivery"]["verified"])
        flow=case.core.auto_flow=AutoFlow(case.core,self.events.append)
        with patch.object(case.wb,"advance",side_effect=AssertionError("unexpected dispatch")):
            flow.tick()
        self.assertTrue(case.core.view(gid)["projectDelivery"]["verified"])
        self.assertEqual({p:p.read_bytes() for p in case.raw()},raw)
        self.assertFalse((path.parent/"acceptance.json").exists())
        self.assertIn(broken,[json.loads(p.read_bytes()) for p in path.parent.glob("verification-prior-*")])
