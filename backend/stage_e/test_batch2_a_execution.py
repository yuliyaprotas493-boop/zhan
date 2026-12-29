"""Real genkernel/GenOrg/gen-runtime. Only membership, billing and review are doubles."""
import json
import multiprocessing
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from stage_e import routes
from stage_e.orchestrator import Workbench, GenerativeOrganization
from stage_e.planner import local_planner
from stage_e.reconcile import recover_after_restart
from stage_e.test_batch1_independent import one_write
from stage_g.dispatch import Appointment, Lease, Ports, Verdict, local_receiver

ENDPOINT = "/api/stage-e/goals"


def graph(text, gid):
    plan = one_write(text, gid)
    template = plan["proposal"]["units"][0]
    base = f"work/{gid}/"
    plan["stations"] = []
    plan["proposal"]["participants"] = []
    plan["proposal"]["units"] = []
    for name, deps in (("left", []), ("right", []), ("join", ["left", "right"])):
        rel = base + ("goal.txt" if deps else name)
        run = dict(template["run"], input={"path": rel, "content": name}, outputs=[rel])
        plan["proposal"]["units"].append(dict(template, id=name, dependsOn=deps, participant=name,
                                              run=run, produces=["goal.txt"] if deps else [],
                                              acceptance=["acceptance"] if deps else []))
        plan["proposal"]["participants"].append({"id": name, "form": "temporary_executor"})
        plan["stations"].append(dict(key=name, seat="gong.1", actions=["build"], owns=[rel]))
    return plan


def crash_after_write(root, body):
    def crash(*args):
        receipt = local_receiver(*args)
        if receipt["status"] != "succeeded":
            raise AssertionError(receipt["status"])
        with (root / "receiver.log").open("a") as f:
            print(args[0].appointment.ticket.invocation_id, file=f, flush=True)
        os._exit(19)

    ports = Ports(lambda t: Appointment(t, "member", "appointment", time.time() + 60),
                  lambda a: Lease(a, "lease", time.time() + 60),
                  lambda _: True, lambda *_: True, lambda *_: None, receive=crash)
    routes.post(Workbench(root, one_write, delegation=ports), ENDPOINT, body)


class Execution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=tmp.name + "/db"))
        self.enterContext(patch("stage_e.model_select.resolve_route", return_value=(None, {"reason": "offline"})))
        self.body = {"text": "保存记录", "requestId": "v9.1"}
        self.calls = []
        self.settled = {}
        self.ports = Ports(
            appoint=lambda t: Appointment(t, "member-" + t.station, "job-" + t.attempt_id, time.time() + 60,
                                          "lead" if t.group else None),
            reserve=lambda a: Lease(a, "lease-" + a.ticket.invocation_id, time.time() + 60),
            authorized=lambda lease: True, settle=self.settle, review=self.review, receive=self.receive)

    def settle(self, lease, receipt):
        self.settled[lease.lease_id] = receipt["status"]
        return True

    @staticmethod
    def review(lease, digest, artifacts):
        return Verdict(lease.appointment.ticket.invocation_id, digest, "independent", True)

    def receive(self, lease, run, candidate, runtime):
        ticket = lease.appointment.ticket
        self.calls.append((ticket.unit_id, lease.lease_id, candidate))
        return local_receiver(lease, run, candidate, runtime)

    def submit(self, planner=one_write, **overrides):
        self.wb = Workbench(self.root, planner, delegation=replace(self.ports, **overrides))
        code, view, _ = routes.post(self.wb, ENDPOINT, self.body)
        self.assertEqual(code, 200, view)
        self.gid = view["id"]
        self.files = self.wb.gdir(self.gid) / "files" / "work" / self.gid
        self.m = self.wb.meta(self.gid)
        self.steps = self.m["delegation"]["history"]
        return view

    def assertReleased(self):
        self.assertEqual(self.wb.org(self.gid).snapshot(self.gid)["resources"]["liveStations"], 0)
        self.assertTrue(all(not c.exists() and lease in self.settled for _, lease, c in self.calls))

    def test_single_rust_write_reconnect_and_cold_handoff(self):
        v = self.submit()
        self.assertTrue(v["task_passed"], self.m["log"])
        self.assertEqual(self.m["delegation"]["mode"], "solo")
        self.assertEqual((self.files / "goal.txt").read_text(), self.body["text"])
        wb = Workbench(self.root, delegation=self.ports)
        self.assertEqual(routes.post(wb, ENDPOINT, self.body)[1]["id"], self.gid)
        self.assertEqual(routes.post(wb, ENDPOINT, dict(self.body, text="changed"))[0], 409)
        self.assertEqual(routes.post(wb, "/api/stage-e/workspaces/" + self.gid + "/handoff", {})[0], 200)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.steps[0]["phase"], "reviewed")
        events = [json.loads(line)["kind"] for line in (wb.gdir(self.gid) / "events.jsonl").read_text().splitlines()]
        self.assertEqual([e[10:] for e in events if e.startswith("delegated_")],
                         ["planned", "assigned", "admitted", "dispatching", "started",
                          "executed", "awaiting_review", "reviewed"])
        self.assertReleased()

    def test_two_simultaneous_private_writes_then_join(self):
        barrier = threading.Barrier(2, timeout=5)
        observations = []

        def receive(lease, run, candidate, runtime):
            name = lease.appointment.ticket.unit_id
            base = candidate / "work" / lease.appointment.ticket.goal_id
            receipt = self.receive(lease, run, candidate, runtime)
            if name != "join":
                barrier.wait()
            observations.append((name, sorted(p.read_text() for p in base.iterdir())))
            return receipt

        v = self.submit(graph, receive=receive)
        self.assertEqual(v["status"], "completed", self.m["log"])
        self.assertEqual(sorted(observations[:2]), [("left", ["left"]), ("right", ["right"])])
        self.assertEqual(observations[-1], ("join", ["join", "left", "right"]))
        self.assertEqual(len({c for _, _, c in self.calls}), 3)
        self.assertEqual(len(self.settled), 3)
        self.assertEqual(self.m["delegation"]["groups"], {"left": "join", "right": "join"})
        self.assertEqual((self.files / "goal.txt").read_text(), "join")
        self.assertReleased()

    def test_local_compare_splits_experiments_only(self):
        self.body["text"] = "比较甲、乙"
        self.assertEqual(self.submit(local_planner)["status"], "completed", self.m["log"])
        probes = [r for r in self.steps if r["unit_id"].startswith("probe-")]
        self.assertEqual(len({p["station"] for p in probes}), 2)
        self.assertEqual(len(list((self.files / "probes").glob("*.json"))), 2)
        self.assertReleased()

    def test_same_member_serialized(self):
        def appoint(t):
            return replace(self.ports.appoint(t), member_id="one")
        v = self.submit(graph, appoint=appoint)
        self.assertEqual(v["status"], "completed", self.m["log"])
        self.assertEqual(len(self.calls), 3)
        self.assertIn("deferred", [r["phase"] for r in self.steps])

    def test_file_overlap_no_dispatch(self):
        def conflict(text, gid):
            plan = graph(text, gid)
            plan["stations"][1]["owns"] = plan["stations"][0]["owns"]
            plan["proposal"]["units"][1]["run"] = plan["proposal"]["units"][0]["run"]
            return plan
        self.assertIn(self.submit(conflict)["status"], ("blocked", "rejected"))
        self.assertFalse(self.calls)
        self.assertFalse(list(self.files.iterdir()))

    def test_waiting_is_not_acceptance(self):
        def wait(sid):
            return {"ok": True, "station": sid, "state": "waiting"}
        with patch.object(GenerativeOrganization, "activate", side_effect=wait):
            self.assertEqual(self.submit()["status"], "blocked")
        self.assertFalse(self.calls)
        self.assertFalse(self.settled)
        self.assertReleased()

    def test_denied_and_missing_bindings(self):
        for i, overrides in enumerate([
                dict(appoint=lambda _: None),
                dict(appoint=lambda t: replace(self.ports.appoint(t), expires_at=0)),
                dict(reserve=lambda _: None),
                dict(reserve=lambda a: replace(self.ports.reserve(a), expires_at=0)),
                dict(authorized=lambda _: False), dict(review=None), dict(settle=None)]):
            with self.subTest(i=i):
                self.body["requestId"] = str(i)
                self.assertEqual(self.submit(**overrides)["status"], "blocked")
                self.assertFalse(self.calls)
                self.assertFalse(list(self.files.iterdir()))
                self.assertReleased()

    def test_unwired_delegated_mode(self):
        wb = Workbench(self.root, one_write)
        with patch("stage_e.execution.invoke") as invoke:
            v = wb.submit("offline", execution_mode="delegated")
            self.assertEqual(v["status"], "blocked")
            invoke.assert_not_called()

    def test_duplicate_lease_rejected(self):
        v = self.submit(graph, reserve=lambda a: replace(self.ports.reserve(a), lease_id="same"))
        self.assertEqual(v["status"], "blocked")
        self.assertFalse(self.calls)
        self.assertReleased()

    def test_cancel_after_private_write(self):
        cancelled = threading.Event()

        def receive(*args):
            r = self.receive(*args)
            if args[0].appointment.ticket.unit_id == "left":
                cancelled.set()
            return r

        v = self.submit(graph, receive=receive, cancelled=lambda t: t.unit_id == "left" and cancelled.is_set())
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.files / "left").exists())
        self.assertFalse((self.files / "goal.txt").exists())
        self.assertReleased()

    def test_undeclared_file_discard_blocks_consumer(self):
        def escape(*args):
            result = self.receive(*args)
            (args[2] / "out-of-scope").write_text("discard")
            return result
        self.assertEqual(self.submit(graph, receive=escape)["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(list(self.files.iterdir()))
        self.assertFalse((self.files.parent.parent / "out-of-scope").exists())
        self.assertReleased()

    def test_retry_only_with_no_effect_and_hard_ceiling(self):
        def fail(lease, run, candidate, runtime):
            t = lease.appointment.ticket
            self.calls.append((t.unit_id, lease.lease_id, candidate))
            return dict(invocationId=t.invocation_id, capabilityId=t.capability, status="failed",
                        noEffect=True, retryable=True)
        self.assertEqual(self.submit(receive=fail, rework=1)["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.settled), 2)
        self.assertReleased()

    def test_pending_review_rechecked_without_reexecution(self):
        v = self.submit(review=lambda *_: None)
        self.assertEqual(v["status"], "awaiting_review")
        self.assertFalse(v["task_passed"])
        wb = Workbench(self.root, delegation=self.ports)
        wb.advance(self.gid)
        self.assertEqual(wb.meta(self.gid)["status"], "completed")
        self.assertEqual(len(self.calls), 1)

    def test_stale_verdict_blocks_join(self):
        v = self.submit(graph, review=lambda *a: replace(self.review(*a), artifact_digest="wrong"))
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.files / "goal.txt").exists())

    def test_lost_ack_is_not_reworked(self):
        def lost(*args):
            self.receive(*args)
            raise TimeoutError
        self.assertEqual(self.submit(receive=lost, rework=1)["status"], "needs_reconcile")
        self.assertEqual(list(self.settled.values()), ["unknown"])
        self.wb.advance(self.gid)
        self.assertEqual(len(self.calls), 1)

    def test_crash_after_real_external_effect(self):
        log = self.root / "receiver.log"

        proc = multiprocessing.get_context("spawn").Process(target=crash_after_write, args=(self.root, self.body))
        proc.start()
        proc.join(15)
        self.assertEqual(proc.exitcode, 19)
        wb = Workbench(self.root, one_write, delegation=self.ports)
        recovered = recover_after_restart(wb)
        self.assertEqual(len(recovered), 1)
        gid = recovered[0]["goalId"]
        wb.advance(gid)
        v = routes.post(wb, ENDPOINT, self.body)[1]
        self.assertEqual(v["status"], "needs_reconcile")
        self.assertEqual(log.read_text().splitlines(), [wb.meta(gid)["delegation"]["history"][0]["invocation_id"]])
        self.assertFalse(self.calls)

    def test_reservation_response_lost(self):
        reserves = []

        def reserve(a):
            reserves.append(a.ticket.invocation_id)
            raise TimeoutError

        self.assertEqual(self.submit(reserve=reserve)["status"], "needs_reconcile")
        self.wb.advance(self.gid)
        self.assertEqual(reserves, [self.steps[0]["invocation_id"]])
        self.assertFalse(self.calls)

    def test_lost_settlement_stops_next_wave(self):
        self.assertEqual(self.submit(graph, settle=lambda *_: False)["status"], "needs_reconcile")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.files / "goal.txt").exists())

    def test_changed_output_while_review_pending(self):
        self.assertEqual(self.submit(graph, review=lambda *_: None)["status"], "awaiting_review")
        (self.files / "right").write_text("changed")
        wb = Workbench(self.root, delegation=self.ports)
        wb.advance(self.gid)
        self.assertEqual(wb.meta(self.gid)["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.files / "goal.txt").exists())

    def test_group_without_lead(self):
        def appointment(t):
            return replace(self.ports.appoint(t), group_lead=None)
        self.assertEqual(self.submit(graph, appoint=appointment)["status"], "blocked")
        self.assertFalse(self.calls)

    def test_rework_known_failure_then_success(self):
        def receive(lease, run, candidate, runtime):
            t = lease.appointment.ticket
            if t.attempt_id.endswith(".a1"):
                self.calls.append((t.unit_id, lease.lease_id, candidate))
                return dict(invocationId=t.invocation_id, capabilityId=t.capability,
                            status="failed", noEffect=True, retryable=True)
            return self.receive(lease, run, candidate, runtime)
        self.assertEqual(self.submit(receive=receive, rework=1)["status"], "completed", self.m["log"])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual((self.files / "goal.txt").read_text(), self.body["text"])
        self.assertReleased()

    def test_completion_refused(self):
        with patch.object(GenerativeOrganization, "complete", return_value={"ok": False}):
            self.assertEqual(self.submit(graph)["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.files / "goal.txt").exists())

    def test_direct_idempotent_submit_and_projection(self):
        wb = Workbench(self.root, one_write, delegation=self.ports)
        v = wb.submit("one", request_id="direct")
        self.assertEqual(wb.submit("one", request_id="direct")["id"], v["id"])
        self.assertEqual(len(self.calls), 1)
        row = v["delegation"]["attempts"][0]
        self.assertEqual(row["goal_id"], v["id"])
        self.assertEqual(row["review"]["artifact_digest"], row["artifact_digest"])
        self.assertEqual(row["invocation_id"], v["runtime"]["receipts"][0]["invocationId"])

    def test_independent_can_advance_while_other_review_is_pending(self):
        def wait_left(lease, *args):
            return None if lease.appointment.ticket.unit_id == "left" else self.review(lease, *args)
        self.assertEqual(self.submit(graph, parallelism=1, review=wait_left)["status"], "awaiting_review")
        self.assertEqual({x[0] for x in self.calls}, {"left", "right"})
        self.assertFalse((self.files / "goal.txt").exists())
        Workbench(self.root, delegation=self.ports).advance(self.gid)
        self.assertEqual([x[0] for x in self.calls].count("join"), 1)

    def test_admission_denied_zero_worker_calls(self):
        with patch.object(GenerativeOrganization, "apply_proposal", return_value={"ok": False}):
            self.assertEqual(self.submit()["status"], "blocked")
        self.assertEqual(self.calls, [])
        self.assertFalse(list(self.files.iterdir()))

    def test_revoked_after_reservation(self):
        checks = iter([True, False])
        self.assertEqual(self.submit(authorized=lambda _: next(checks))["status"], "blocked")
        self.assertFalse(self.calls)
        self.assertEqual(list(self.settled.values()), ["denied"])
        self.assertReleased()

    def test_same_reviewer_not_allowed(self):
        def review(lease, *args):
            return replace(self.review(lease, *args), reviewer_id=lease.appointment.member_id)
        self.assertEqual(self.submit(graph, review=review)["status"], "blocked")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.files / "goal.txt").exists())

    def test_tampered_receipt_never_retried(self):
        def receive(*args):
            return dict(self.receive(*args), invocationId="foreign")
        self.assertEqual(self.submit(receive=receive, rework=1)["status"], "needs_reconcile")
        self.assertFalse(list(self.files.iterdir()))
        self.assertEqual(len(self.calls), 1)

    def test_explicit_missing_ports_never_uses_legacy(self):
        wb = Workbench(self.root, one_write, delegation=None)
        with patch("stage_e.execution.invoke") as invoke:
            self.assertEqual(wb.submit("zero")["status"], "blocked")
            invoke.assert_not_called()

    def test_legacy_read_and_resume(self):
        old = Workbench(self.root, one_write)
        v = old.submit("旧目标")
        self.assertTrue(v["task_passed"])
        new = Workbench(self.root, delegation=self.ports)
        new.advance(v["id"])
        self.assertEqual(new.view(v["id"])["runtime"]["receiptCount"], 1)
        self.assertFalse(self.calls)
