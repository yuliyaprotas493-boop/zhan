"""Durable intake and cold resumes on a real private project. No signer or owner acceptance."""
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import org_bridge, request_identity
from .auto_flow import AutoFlow
from .local_project import open_project
from .project_intent import DUPLICATES, HANDOVER, OBJECTIVE, confirm, preview
from .project_queue import remaining


class Orders(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root, self.src = base / "w", base / "samples"
        self.src.mkdir()
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(base / "test.sqlite3"),
                                    STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        for i in range(5):
            (self.src / f"{i} 资料.txt").write_bytes(bytes([i % 3]))
        self.open()
        self.addCleanup(lambda: self.host.close())

    def open(self):
        host = self.host = open_project(self.root, self.src, OBJECTIVE, duplicates=True, handover_check=True)
        host.approved_objective = OBJECTIVE
        host.confirm_plan = False
        host.trusted_reviewer = dict(member="test", instance="test", family="observer", public_key="a" * 64)
        self.events = []
        self.flow = host.auto_flow = AutoFlow(host, self.events.append)
        self.wb = host.workbench

    def restart(self):
        self.host.close()
        self.open()

    def submit(self):
        text = "请帮我检查这些文件，准备交接"
        pre, ref = preview(self.host, text)
        self.assertEqual(pre["objective"], HANDOVER)
        self.assertEqual(pre["files"], 5)
        self.assertIs(pre["autoStart"], True)
        self.request = dict(text=text, requestId="queued", confirmation=pre["confirmation"])
        view = confirm(self.host, self.request)
        self.gid, self.ref = view["id"], ref
        self.assertEqual((view["text"], view["status"]), (text, "running"))
        self.assertFalse(self.receipts())
        self.assertFalse(remaining(self.host))

    def receipts(self):
        return {p: p.read_bytes() for p in self.host.root.glob("units/*/runtime/receipts/*.json")}

    def test_cold_restart_and_retry(self):
        self.assertEqual(set(remaining(self.host)), {OBJECTIVE, DUPLICATES, HANDOVER})
        self.submit()
        self.restart()
        self.assertEqual(confirm(self.host, self.request)["id"], self.gid)
        self.assertFalse(self.receipts())
        self.flow.tick()
        self.assert_pending()
        raw = self.receipts()
        self.restart()
        self.flow.tick()
        self.assert_pending()
        self.assertEqual(self.receipts(), raw)

    def test_two_multiwave_orders_share_capacity_without_mixing_claims(self):
        request = "这五份文件里有没有内容相同的？"
        pre, _ = preview(self.host, request)
        body = dict(requestId="find-twins", text=request, confirmation=pre["confirmation"])
        one = confirm(self.host, body)
        two = self.host.submit_text(OBJECTIVE, request_id="catalogue")
        self.assertEqual((one["status"], two["status"]), ("running", "running"))
        self.assertEqual(self.receipts(), {})
        self.assertEqual(remaining(self.host), [])
        self.restart()
        self.assertEqual(confirm(self.host, body)["id"], one["id"])
        self.flow.tick()
        before = self.receipts()
        self.assertEqual(len(before), 10)
        for view in (one, two):
            self.gid = view["id"]
            meta = self.wb.meta(self.gid)
            self.assertEqual((meta["text"], meta["status"]), (view["text"], "awaiting_review"))
            self.assertEqual(meta["attempts"], {f"file-{i}": 1 for i in range(1,6)})
            self.assertNotIn(self.gid, self.flow.attention)
            self.assertFalse(meta["modelCalls"])
        self.restart()
        self.flow.tick()
        self.assertEqual(before, self.receipts())

    def test_revoking_a_queued_question_prevents_its_first_wave(self):
        view = self.host.submit_text(DUPLICATES, request_id="do-not-start")
        self.assertEqual(view["status"], "running")
        (self.root / "REVOKED").touch()
        self.flow.tick()
        self.assertFalse(self.receipts())
        with self.assertRaises(Refusal):
            self.host.submit_text(DUPLICATES, request_id="do-not-start")

    def test_checklist_requires_a_single_unambiguous_line_per_path(self):
        from .project_jobs import safe_path
        self.assertEqual(safe_path("样例/原件 1.txt"), "样例/原件 1.txt")
        for separator in ("\n", "\r", "\x7f", "\x85", "\u2028", "\u2029"):
            with self.subTest(code=ord(separator)), self.assertRaises(Refusal):
                safe_path("样例/前" + separator + "后.txt")

    def assert_pending(self):
        m = self.wb.meta(self.gid)
        self.assertEqual(len(self.receipts()), 5)
        self.assertEqual(m["attempts"], {f"file-{i}": 1 for i in range(1, 6)})
        self.assertEqual(m["status"], "awaiting_review")
        self.assertEqual(len(m["delegation"]["pending"]), 5)
        self.assertTrue(all(r["settled"] for r in m["delegation"]["history"]))
        self.assertFalse(m["modelCalls"])
        self.assertNotIn(self.gid, self.flow.attention)
        self.assertFalse((self.wb.gdir(self.gid) / "acceptance.json").exists())

    def first_wave(self):
        self.submit()
        run = org_bridge.wave

        def interrupt(*args):
            run(*args)
            raise SystemExit("power loss after saving a fully settled wave")

        with patch.object(org_bridge, "wave", interrupt), self.assertRaises(SystemExit):
            self.flow.tick()
        raw = self.receipts()
        self.assertTrue(0 < len(raw) < 5)
        return raw

    def test_resumes_only_missing_units_after_fully_settled_wave(self):
        raw = self.first_wave()
        self.restart()
        self.flow.tick()
        self.assert_pending()
        self.assertLessEqual(raw.items(), self.receipts().items())

    def test_missing_raw_evidence_stops_subsequent_dispatch(self):
        raw = self.first_wave()
        next(iter(raw)).unlink()
        self.restart()
        self.assert_stopped()

    def test_lost_settlement_stops_subsequent_dispatch(self):
        self.first_wave()
        m = self.wb.meta(self.gid)
        m["delegation"]["history"][0]["settled"] = False
        self.wb.save(m)
        self.restart()
        self.assert_stopped()

    def test_changed_input_identity(self):
        self.submit()
        m = self.wb.meta(self.gid)
        m["text"] = HANDOVER
        self.wb.save(m)
        self.assert_stopped()

    def test_lost_claim_does_not_grant_another_order(self):
        self.submit()
        (self.host.root / "orders" / self.ref).unlink()
        for objective in (HANDOVER, DUPLICATES, OBJECTIVE):
            with self.assertRaises(Refusal):
                self.host.submit_text(objective, request_id="another")
        self.assert_stopped()

    def test_missing_ledger_does_not_create_new_registration(self):
        self.submit()
        ledger = self.wb.root / ".requests.sqlite3"
        ledger.unlink()
        with self.assertRaises(Refusal):
            confirm(self.host, self.request)
        self.assertFalse(ledger.exists())
        self.assert_stopped()

    def test_unknown_state_stops_advance(self):
        self.first_wave()
        m = self.wb.meta(self.gid)
        m["kernelState"]["units"][0]["status"] = "unknown"
        self.wb.save(m)
        self.assert_stopped()

    def assert_stopped(self):
        raw = self.receipts()
        with self.assertLogs(level="WARNING"):
            self.flow.tick()
        self.assertIn(self.gid, self.flow.attention)
        self.assertEqual(self.receipts(), raw)
        with self.assertRaises((Refusal, OSError)):
            self.host.advance(self.gid)
        self.assertEqual(self.receipts(), raw)

    def test_pause_before_first_dispatch_and_revocation_before_resume(self):
        self.submit()
        self.host.control(self.gid, "pause")
        self.restart()
        self.flow.tick()
        self.assertFalse(self.receipts())
        (self.root / "REVOKED").touch()
        with self.assertRaises(Refusal):
            self.host.control(self.gid, "resume")
        self.flow.tick()
        self.assertFalse(self.receipts())

    def test_full_claim_before_submit_and_no_authority_upgrade(self):
        view = self.host.submit_text(DUPLICATES, request_id="one")
        self.assertEqual(view["status"], "running")
        self.assertFalse(self.receipts())
        self.assertEqual(remaining(self.host), [OBJECTIVE])
        with self.assertRaises(Refusal):
            self.host.submit_text(HANDOVER, request_id="two")
        self.flow.tick()
        self.assertEqual(self.wb.meta(view["id"])["status"], "awaiting_review")
        self.assertEqual(len(self.receipts()), 5)
        with self.assertRaises(Refusal):
            open_project(self.root, self.src, OBJECTIVE, duplicates=True)

    def test_replay_cannot_lock_empty_goal_directory_before_original_writer(self):
        body = dict(text=HANDOVER, requestId="collision")
        gid = "g-1234567890"
        with sqlite3.connect(self.wb.root / ".requests.sqlite3") as db:
            db.execute(request_identity.REQUEST_TABLE)
            db.execute("INSERT INTO requests VALUES (?,?,?)",
                       (body["requestId"], request_identity.request_digest(body), gid))
        db.close()
        self.wb.gdir(gid).mkdir()
        with self.assertRaises(request_identity.Busy):
            request_identity.submit(self.wb, body)
        self.assertEqual(list(self.wb.gdir(gid).iterdir()), [])
