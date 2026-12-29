"""Isolated contention and owner projection. No inference, budget or signature."""
import json
import os
import socket
from threading import Event
from unittest import TestCase, mock
from uuid import uuid4

from batch2_protocol import Refusal, digest
from . import development_queue, development_view, proposal_call, test_development as admission
from .local_project import _publish


class DevelopmentWait(TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(admission, "ASSETS", None))
        self.case = admission.DevelopmentAdmission()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.gid = self.case.send()[1]["id"]
        self.q = self.case.manager.queue
        self.d = self.q.wb.gdir(self.gid)

    def test_actual_contention_marks_only_waiting_goal_and_pause_clears_it(self):
        other = self.case.send(text="另一项任务", requestId="another-request")[1]["id"]
        address = "\0zhan.test." + uuid4().hex
        entered, cleared = Event(), Event()

        def publish(event):
            if event == {"goalId": self.gid}:
                if getattr(self.q, "compute_wait", None) == (self.gid, 1):
                    entered.set()
                elif entered.is_set():
                    cleared.set()

        with (socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as held,
              mock.patch.object(proposal_call, "_cpu_address", return_value=address),
              mock.patch.object(proposal_call, "ProposalCall", side_effect=AssertionError) as dispatch):
            held.bind(address)
            with self.q.serve(publish):
                self.assertTrue(entered.wait(5))
                view = self.case.host.view(self.gid)
                self.assertEqual(view["statusLabel"], "等待本机算力")
                progress = view["development"]
                self.assertEqual(progress["phase"], "preparing")
                self.assertIn("尚未发出新的调用", progress["summary"])
                self.assertNotIn(other, progress["summary"])
                self.assertFalse(progress["calls"])
                self.assertFalse((self.d/"proposal-1-1").exists())
                self.assertNotIn("算力", self.case.host.view(other)["development"]["summary"])
                paused = self.q.control(self.gid, "pause")["development"]
                self.assertEqual(paused["phase"], "paused")
                self.assertNotIn("算力", paused["summary"])
                self.assertTrue(cleared.wait(3))
            self.assertIsNone(self.q.compute_wait)
            dispatch.assert_not_called()

    def test_wait_keeps_prior_feedback_and_settled_calls_below_live_and_blocked_status(self):
        # Projection-only fixtures. No simulated model results or verdicts are saved.
        self.q.active = self.gid
        self.q.compute_wait = (self.gid, 2)
        _publish(self.d/"requested-2.json", True)
        history = [dict(unit="proposal-1-1", role="decision", member="one", settled=True)]
        original = development_view.read_json

        def read(path):
            return {"record": {}} if path.name == "decision-1.json" else original(path)

        def project():
            return self.case.host.view(self.gid)["development"]

        with (mock.patch.object(development_view, "read_json", side_effect=read),
              mock.patch.object(development_view, "calls", side_effect=lambda *a, **kw: [dict(r) for r in history]),
              mock.patch.object(self.q, "checked_trial",
                                return_value=(dict(decision="revise", reason="保留原有行为"), {}))):
            progress = project()
            self.assertIn("等待本机算力", progress["summary"])
            self.assertEqual(progress["feedback"], "保留原有行为")
            self.assertTrue(progress["calls"][0]["settled"])
            self.q.compute_wait = (self.gid, 1)
            self.assertNotIn("算力", project()["summary"])
            self.q.compute_wait = (self.gid, 2)
            history.append(dict(unit="proposal-2-1", role="engineering", member="two", settled=False))
            self.assertIn("首席工程师", project()["summary"])
            history.pop()
            _publish(self.d/"development-stop.json", dict(reason="unknown"))
            blocked = project()
            self.assertEqual(blocked["phase"], "blocked")
            self.assertNotIn("算力", blocked["summary"])


class TrialInbox(TestCase):
    """An isolated saved proposal and an unsigned reply. No signer or model."""
    def setUp(self):
        self.enterContext(mock.patch.object(admission, "ASSETS", None))
        self.case = admission.DevelopmentAdmission()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.gid = self.case.send()[1]["id"]
        self.q = self.case.manager.queue
        self.d = self.q.wb.gdir(self.gid)
        self.draft = self.enterContext(mock.patch.object(development_queue.Queue, "_draft",
                                                         side_effect=AssertionError("no dispatch")))
        self.submit = self.enterContext(mock.patch.object(type(self.q.wb), "submit",
                                                          side_effect=AssertionError("no write")))
        result = dict(understanding="离线收件测试", acceptance=["仅修改主题"], rationale="测试",
                      edits=[dict(path="view.ts", old="light", new="dark")])
        entry = dict(round=1, mandate=digest(self.case.manager.mandate(self.gid)), result=result)
        _publish(self.d/"proposal-1.json", self.case.host.store("proposal", entry))
        self.q._step(self.q.pending.get_nowait())
        self.stop = self.d/"development-stop.json"
        request = json.loads((self.d/"trial-1.json").read_text())
        self.path = self.case.host.root/"trial-requests"/(request+".decision")
        record = dict(request=request, decision="pass", reason="仅测试收件", evidence=digest("test"))
        self.data = json.dumps(dict(record=record, signature=""), ensure_ascii=False).encode()

    def tearDown(self):
        self.draft.assert_not_called()
        self.submit.assert_not_called()
        self.assertTrue(self.q.pending.empty())
        for name in ("approved-plan.json", "requested-2.json", "meta.json"):
            self.assertFalse((self.d/name).exists())

    def restart(self):
        self.case.host.close()
        self.case.open()
        self.q = self.case.manager.queue
        self.enterContext(self.q.serve(lambda _: None))
        self.q.scan()

    def assert_stopped(self):
        with self.assertLogs(level="WARNING"):
            self.q.scan()
        self.assertEqual(json.loads(self.stop.read_bytes()), dict(reason="verification"))
        self.assertNotIn(self.gid, self.q.waiting)

    def test_lost_request_is_restored_once_without_a_new_call(self):
        path = self.path.with_suffix(".json")
        raw = path.read_bytes()
        pointer = (self.d / "trial-1.json").read_bytes()
        saved = (self.d / "proposal-1.json").read_bytes()
        path.unlink()
        with mock.patch.object(self.q, "_build", wraps=self.q._build) as build:
            self.q.scan()
            self.assertEqual(path.read_bytes(), raw)
            stamp = path.stat().st_ctime_ns
            for _ in range(6):
                self.q.scan()
            self.assertEqual(path.stat().st_ctime_ns, stamp)
            self.assertEqual(build.call_count, 1)
        self.assertEqual((self.d / "trial-1.json").read_bytes(), pointer)
        self.assertEqual((self.d / "proposal-1.json").read_bytes(), saved)
        self.assertIn(self.gid, self.q.waiting)
        self.assertFalse(self.stop.exists())
        self.assertFalse(self.path.exists())

    def test_wrong_request_not_overwritten_or_accepted(self):
        path = self.path.with_suffix(".json")
        path.write_bytes(b"{}")
        self.assert_stopped()
        self.assertEqual(path.read_bytes(), b"{}")
        self.assertFalse(self.path.exists())

    def test_lost_request_respects_pause_until_resume(self):
        path = self.path.with_suffix(".json")
        raw = path.read_bytes()
        self.q.control(self.gid, "pause")
        path.unlink()
        self.q.scan()
        self.assertFalse(path.exists())
        self.q.control(self.gid, "resume")
        self.q.scan()
        self.assertEqual(path.read_bytes(), raw)
        self.assertFalse(self.stop.exists())

    def test_absent_request_is_not_reissued_under_changed_authority(self):
        path = self.path.with_suffix(".json")
        path.unlink()
        with mock.patch.object(self.case.manager, "current", return_value=False):
            self.q.scan()
            self.q.scan()
        self.assertFalse(path.exists())
        self.assertIn(self.gid,self.q.suspended)

    def test_changed_pointer_never_publishes_another_request(self):
        path = self.path.with_suffix(".json")
        path.unlink()
        (self.d / "trial-1.json").write_text(json.dumps("0"*64))
        self.assert_stopped()
        self.assertFalse(path.exists())

    def test_every_prefix_waits_without_rescanning_but_complete_unsigned_stops(self):
        for raw in (self.data, json.dumps(json.loads(self.data)).encode()):
            for end in range(len(raw)):
                self.path.write_bytes(raw[:end])
                self.assertIsNone(development_queue._read_decision(self.path)[0], end)
        with mock.patch.object(self.q, "_build", wraps=self.q._build) as build:
            self.q.scan()
            self.q.scan()
            self.assertEqual(build.call_count, 1)
        self.assertFalse(self.stop.exists())
        self.restart()
        self.assertIn(self.gid, self.q.waiting)
        self.assertFalse(self.stop.exists())
        with self.path.open("ab") as stream:
            stream.write(raw[-1:])
        with mock.patch.object(development_queue, "_verified", wraps=development_queue._verified) as check:
            self.assert_stopped()
            self.q.scan()
            check.assert_called_once()
        self.assertFalse((self.d/"decision-1.json").exists())

    def test_disappears_while_opening_then_reappears(self):
        self.path.write_bytes(self.data[:10])
        original = os.open

        def missing(path, *args, **kwargs):
            if path == self.path:
                self.path.unlink()
            return original(path, *args, **kwargs)

        with mock.patch.object(os, "open", side_effect=missing):
            self.q.scan()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.stop.exists())
        self.path.write_bytes(self.data)
        self.assert_stopped()

    def test_replacement_during_open_stops_and_restart_does_not_reopen(self):
        self.path.write_bytes(self.data[:10])
        replacement = self.path.with_suffix(".new")
        replacement.write_bytes(self.data[:20])
        original = os.open

        def swapped(path, *args, **kwargs):
            if path == self.path:
                replacement.replace(path)
            return original(path, *args, **kwargs)

        with mock.patch.object(os, "open", side_effect=swapped):
            self.assert_stopped()
        old = self.stop.read_bytes()
        self.path.write_bytes(self.data)
        with mock.patch.object(development_queue, "_read_decision", side_effect=AssertionError) as read:
            self.restart()
            read.assert_not_called()
        self.assertEqual(self.stop.read_bytes(), old)

    def test_only_regular_truncated_objects_wait(self):
        for raw in (b'{"record":}', b"not json", b'{"a":"\\uXY', b"null", b"{" * 8193):
            self.path.write_bytes(raw)
            self.assertRaises(Refusal, development_queue._read_decision, self.path)
        self.path.write_bytes(b'{')
        other = self.path.with_suffix(".partial")
        other.symlink_to(self.path)
        self.assertRaises(Refusal, development_queue._read_decision, other)
        other.unlink()
        os.link(self.path, other)
        self.assert_stopped()

    def test_previously_recorded_reply_cannot_be_downgraded_to_waiting(self):
        _publish(self.d/"decision-1.json", {"fixture": "already recorded"})
        self.path.write_bytes(self.data[:10])
        self.assert_stopped()

    def test_missing_reply_after_recorded_result_is_terminal_on_restart(self):
        _publish(self.d/"decision-1.json", {"fixture": "already recorded"})
        with self.assertLogs(level="WARNING"):
            self.restart()
        self.assertEqual(json.loads(self.stop.read_bytes()), dict(reason="verification"))

    def test_completed_reply_cannot_bypass_pause(self):
        self.path.write_bytes(self.data[:20])
        self.q.scan()
        self.q.control(self.gid, "pause")
        self.path.write_bytes(self.data)
        with mock.patch.object(development_queue, "_decision", wraps=development_queue._decision) as consume:
            self.q.scan()
            self.assertFalse(self.stop.exists())
            consume.assert_not_called()
            self.q.control(self.gid, "resume")
            self.assert_stopped()
            consume.assert_called_once()
