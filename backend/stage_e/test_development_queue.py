"""Offline scheduling tests. No inference, private keys, signatures or real approval."""
from hashlib import sha256
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import test_development as admission
from .development_queue import serialized
from .local_project import _publish
from .orchestrator import read_json


class ReviewQueue(TestCase):
    def setUp(self):
        self.enterContext(patch.object(admission, "ASSETS", None))
        self.case = admission.DevelopmentAdmission()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.blocked, self.release, self.revised = Event(), Event(), Event()
        self.generate = self.enterContext(patch("stage_e.proposal_call.generate", side_effect=AssertionError))
        self.propose = self.enterContext(patch("stage_e.development_queue.propose", side_effect=self.draft))
        self.gid = self.case.send()[1]["id"]
        self.d = self.case.manager.wb.gdir(self.gid)

    def draft(self, wish, files, infer, *, feedback, version):
        if wish == "另一个目标":
            self.blocked.set()
            if not self.release.wait(10):
                raise AssertionError("worker was not released")
        if feedback:
            self.revised.set()
        return dict(understanding="本地调度测试", acceptance=["仅修改主题"], rationale="测试",
                    edits=[dict(path="view.ts", old="light", new="dark")])

    def start(self):
        self.other = self.case.send(text="另一个目标", requestId="another-request")[1]["id"]
        self.q = self.case.manager.queue
        self.enterContext(self.q.serve(lambda event: None))
        self.addCleanup(self.release.set)
        self.assertTrue(self.blocked.wait(5))
        self.assertEqual(self.q.active, self.other)

    def decision(self, verdict, number=1, *, recorded_reason="重新核对效果", **changes):
        checksum = read_json(self.d/f"trial-{number}.json")
        path = self.case.host.root/"trial-requests"/(checksum+".json")
        fixture = dict(requestOriginal=path.read_text(), requestSHA256=checksum,
                       decision=verdict, reason=recorded_reason,
                       methods=["synthetic scheduler fixture"], rawLogs={"synthetic":"no execution"})
        fixture.update(changes)
        record = dict(request=checksum, decision=verdict, reason=recorded_reason,
                      evidence=sha256(serialized(fixture)).hexdigest())
        _publish(path.with_suffix(".evidence"), fixture)
        _publish(path.with_suffix(".decision"), dict(record=record,signature="00"*64))
        return path.with_suffix(".evidence")

    def test_invalid_signature_is_rejected_while_worker_busy(self):
        self.start()
        self.decision("pass")
        self.q.scan()
        self.assertEqual(read_json(self.d/"development-stop.json"), dict(reason="verification"))
        self.assertFalse((self.d/"decision-1.json").exists())
        self.assertFalse((self.d/"approved-plan.json").exists())
        self.assertEqual(self.q.active, self.other)
        self.generate.assert_not_called()

    def test_missing_evidence_survives_restart_and_resumes_once(self):
        q = self.case.manager.queue
        q._step(q.pending.get_nowait())
        path = self.decision("pass")
        raw = path.read_bytes()
        path.unlink()
        with patch("stage_e.development_queue._verified",return_value=True):
            q.scan()
            self.assertEqual(self.case.host.view(self.gid)["statusLabel"], "等待独审材料")
            self.case.host.close()
            self.case.open()
            manager = self.case.manager
            q = manager.queue
            self.enterContext(q.serve(lambda _:None))
            q.scan()
            with patch("stage_e.development_queue._read_decision",side_effect=AssertionError):
                for _ in range(4):
                    q.scan()
            self.assertEqual(self.case.host.view(self.gid)["statusLabel"], "等待独审材料")
            self.assertFalse((self.d/"decision-1.json").exists())
            self.assertFalse((self.d/"approved-plan.json").exists())
            self.assertTrue(q.pending.empty())
            path.write_bytes(raw[:-4])
            q.scan()
            self.assertEqual(self.case.host.view(self.gid)["statusLabel"], "独审材料需核对")
            self.assertFalse((self.d/"decision-1.json").exists())
            path.write_bytes(raw)
            with (patch.object(manager,"restore"), patch.object(manager.wb,"submit") as submit):
                q.scan()
                q.scan()
                submit.assert_called_once()
            self.assertEqual(q.validate_approval(manager.mandate(self.gid)),
                             self.case.host.resolve(read_json(self.d/"approved-plan.json")))
            path.unlink()
            self.assertRaisesRegex(Refusal, "CHANGED_TRIAL_REVIEW", q.validate_approval, manager.mandate(self.gid))
        self.assertEqual(self.propose.call_count,1)
        self.generate.assert_not_called()

    def test_invalid_evidence_does_not_approve_or_spend_on_revision(self):
        self.start()
        for result in ("pass","revise"):
            for case in (dict(methods=[]),dict(methods=[" "]),dict(rawLogs={}),dict(rawLogs={"tsc":" "}),
                         dict(rawLogs={"a":None}),dict(reason="another decision"),dict(requestOriginal="{}"),
                         dict(requestSHA256="0"*64),dict(decision="revise" if result=="pass" else "pass")):
                with self.subTest(result=result,case=case), patch("stage_e.development_queue._verified",return_value=True):
                    path = self.decision(result,**case)
                    self.q.scan()
                    view = self.case.host.view(self.gid)
                    self.assertEqual(view["statusLabel"], "独审材料需核对")
                    self.assertNotIn("synthetic",str(view))
                    self.assertFalse((self.d/"approved-plan.json").exists())
                    self.assertFalse((self.d/"decision-1.json").exists())
                    self.assertTrue(self.q.pending.empty())
                    path.unlink()
                    path.with_suffix(".decision").unlink()
        self.generate.assert_not_called()

    def test_evidence_rechecks_current_authority_before_recording(self):
        self.start()
        path = self.decision("revise")
        raw = path.read_bytes()
        path.unlink()
        with patch("stage_e.development_queue._verified",return_value=True):
            self.q.scan()
            self.q.control(self.gid,"pause")
            path.write_bytes(raw)
            self.q.scan()
            self.assertFalse((self.d/"decision-1.json").exists())
            self.q.control(self.gid,"resume")
            with patch.object(self.case.manager,"current",return_value=False):
                self.q.scan()
        self.assertIn(self.gid,self.q.suspended)
        self.assertFalse((self.d/"decision-1.json").exists())
        self.assertTrue(self.q.pending.empty())
        self.generate.assert_not_called()

    def test_indirect_evidence_and_duplicated_decision_are_rejected(self):
        self.start()
        path = self.decision("pass")
        decision = path.with_suffix(".decision")
        from .development_queue import _read_decision
        raw = decision.read_bytes()
        decision.write_bytes(b'{"record":{},'+raw[1:])
        self.assertRaises(Refusal, _read_decision, decision)
        decision.write_bytes(raw)
        source = path.rename(path.with_suffix(".other"))
        path.symlink_to(source)
        with patch("stage_e.development_queue._verified",return_value=True):
            self.q.scan()
        self.assertEqual(read_json(self.d/"development-stop.json"),dict(reason="verification"))
        self.assertFalse((self.d/"decision-1.json").exists())
        self.assertTrue(self.q.pending.empty())

    def test_legacy_replay_does_not_change_request_bytes(self):
        self.start()
        m = self.case.manager.mandate(self.gid)
        entry = self.case.host.resolve(read_json(self.d/"proposal-1.json"))
        _, current = self.q._build(m,entry)
        self.assertEqual(current["protocol"],"zhan.change.trial.v2")
        self.assertRaises(Refusal,self.q._build,dict(m,reviewProtocol="unknown"),entry)
        del m["reviewProtocol"]
        _, prior = self.q._build(m,entry)
        self.assertEqual(prior,dict(current,protocol="zhan.change.trial.v1"))

    def test_simulated_revision_is_visible_then_drafted_only_once(self):
        self.start()
        self.decision("revise")
        with (patch("stage_e.development_queue._verified", return_value=True),
              patch("stage_e.proposal_trace.replay", return_value=[])):
            for _ in range(3):
                self.q.scan()
            self.assertEqual(read_json(self.d/"decision-1.json")["record"]["decision"], "revise")
            self.assertEqual(self.case.host.view(self.gid)["development"]["phase"], "revision")
            self.assertFalse((self.d/"requested-2.json").exists())
            self.assertEqual(self.q.pending.qsize(), 1)
            self.assertEqual(self.q.active, self.other)
            self.assertEqual(self.propose.call_count, 2)
            self.release.set()
            self.assertTrue(self.revised.wait(5))
            self.assertEqual(self.propose.call_count, 3)
            self.assertEqual(self.propose.call_args.kwargs["feedback"], "重新核对效果")
            self.assertTrue(self.q.pending.empty())
        self.generate.assert_not_called()

    def test_cold_start_simulated_pass_reaches_submit_once(self):
        q = self.case.manager.queue
        q._step(q.pending.get_nowait())
        self.decision("pass")
        self.case.host.close()
        self.case.open()
        self.start()
        with (patch("stage_e.development_queue._verified", return_value=True) as verify,
              patch.object(self.case.manager, "restore") as audit,
              patch.object(self.q.wb, "submit") as submit):
            threads = [Thread(target=self.q.scan) for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(3)
                self.assertFalse(thread.is_alive())
            verify.assert_called_once()
            audit.assert_called_once_with(self.gid)
            submit.assert_called_once()
            self.assertEqual(submit.call_args.kwargs["_gid"], self.gid)
        self.assertEqual(self.q.active, self.other)
        self.assertTrue(self.q.pending.empty())
        self.assertEqual(self.propose.call_count, 2)
        self.generate.assert_not_called()

    def test_pause_resume_and_revocation(self):
        self.start()
        self.decision("revise")
        self.q.control(self.gid,"pause")
        with patch("stage_e.development_queue._verified", return_value=True) as verify:
            self.q.scan()
            self.q.control(self.gid,"resume")
            (self.case.root/"DEVELOPMENT_REVOKED").touch()
            self.q.scan()
            verify.assert_not_called()
        self.assertFalse((self.d/"decision-1.json").exists())
        self.assertTrue(self.q.pending.empty())
        self.generate.assert_not_called()

    def test_missing_proposal_cannot_trigger_another_call(self):
        self.start()
        self.decision("revise")
        (self.d/"proposal-1.json").unlink()
        self.q.scan()
        self.assertEqual(read_json(self.d/"development-stop.json"), dict(reason="unknown"))
        self.assertTrue(self.q.pending.empty())
        self.assertEqual(self.propose.call_count, 2)
        self.generate.assert_not_called()

    def test_pause_during_signature_check_defers_publication(self):
        self.start()
        self.decision("revise")
        entered, resume = Event(), Event()

        def verifying(*args):
            entered.set()
            return resume.wait(4)

        with patch("stage_e.development_queue._verified", side_effect=verifying):
            reader = Thread(target=self.q.scan)
            reader.start()
            try:
                self.assertTrue(entered.wait(2))
                self.q.control(self.gid, "pause")
            finally:
                resume.set()
                reader.join(3)
            self.assertFalse(reader.is_alive())
            self.assertFalse((self.d/"decision-1.json").exists())
            self.assertTrue(self.q.pending.empty())
            self.q.control(self.gid, "resume")
            self.q.scan()
            self.assertTrue((self.d/"decision-1.json").exists())
            self.assertEqual(self.q.pending.qsize(), 1)

    def test_cold_start_second_revision_stops_without_third_call(self):
        q = self.case.manager.queue
        q._step(q.pending.get_nowait())
        self.decision("revise")
        with (patch("stage_e.development_queue._verified", return_value=True),
              patch("stage_e.proposal_trace.replay", return_value=[])):
            q._step(self.gid)
            self.decision("revise", number=2, recorded_reason="第二次仍有遮挡")
            self.case.host.close()
            self.case.open()
            self.start()
            self.q.scan()
            self.assertEqual(read_json(self.d/"development-stop.json"), dict(reason="rejected"))
            self.assertTrue((self.d/"decision-2.json").exists())
            view = self.case.host.view(self.gid)["development"]
            self.assertEqual(view["feedback"], "第二次仍有遮挡")
            self.assertNotIn("review",view)
            self.assertEqual(view["roundReviews"], [
                dict(attempt=1,decision="revise",reason="重新核对效果"),
                dict(attempt=2,decision="revise",reason="第二次仍有遮挡")])
            self.assertNotIn("synthetic",str(view))
            missing = self.case.host.root/"trial-requests"/(read_json(self.d/"trial-1.json")+".evidence")
            missing.unlink()
            with self.assertRaisesRegex(Refusal, "CHANGED_TRIAL_REVIEW"):
                self.case.host.view(self.gid)
            self.assertTrue(self.q.pending.empty())
            self.assertEqual(self.propose.call_count, 3)
            self.generate.assert_not_called()

    def test_second_attempt_cannot_use_a_draft_without_actual_initial_receipts(self):
        q = self.case.manager.queue
        q._step(q.pending.get_nowait())
        self.decision("revise")
        with patch("stage_e.development_queue._verified", return_value=True):
            q.scan()
            q.pending.put(None)
            q._run()
        self.assertTrue((self.d/"development-stop.json").is_file())
        self.assertEqual(self.propose.call_count,1)
        self.generate.assert_not_called()

    def test_revision_still_requires_model_budget(self):
        q = self.case.manager.queue
        q._step(q.pending.get_nowait())
        self.decision("revise")
        with (patch("stage_e.development_queue._verified", return_value=True),
              patch("stage_e.development_queue.inference", side_effect=Refusal("BUDGET_EXHAUSTED")) as budget):
            q.scan()
            budget.assert_not_called()
            q.pending.put(None)
            q._run()
            budget.assert_called_once()
        self.assertEqual(read_json(self.d/"development-stop.json"), dict(reason="budget"))
        self.assertEqual(self.propose.call_count, 1)
        self.generate.assert_not_called()

    def test_existing_unknown_stop_blocks_even_with_decision_on_disk(self):
        q = self.case.manager.queue
        q._step(q.pending.get_nowait())
        self.decision("revise")
        _publish(self.d/"development-stop.json", dict(reason="unknown"))
        self.case.host.close()
        self.case.open()
        self.start()
        with patch("stage_e.development_queue._verified", return_value=True) as verify:
            self.q.scan()
            verify.assert_not_called()
        self.assertFalse((self.d/"decision-1.json").exists())
        self.assertTrue(self.q.pending.empty())
        self.assertEqual(read_json(self.d/"development-stop.json"), dict(reason="unknown"))
