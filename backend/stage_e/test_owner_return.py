"""Owner's decision on an already checked, commissioned delivery. No real identities."""
from contextlib import closing
from unittest import TestCase, mock

from batch2_protocol import digest
from verification import project_review
from . import development_intake, engineering, test_engineering_acceptance as fixture, work_order

REASON = "空格不能被清掉。\n请把最后一行换成新的说明。"


class OwnerReturn(TestCase):
    def setUp(self):
        self.f = f = fixture.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.deliver()
        self.payload = dict(f.body, reason=REASON, action="revise")

    def counts(self):
        with closing(development_intake._db(self.f.host.changes, read_only=True)) as db:
            return tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                         ("requests", "development_orders", "development_returns"))

    def test_owner_only_current_verified_version_and_one_choice(self):
        f = self.f
        f.post("return", self.payload, status=409)
        f.verify()
        status = f.host.view(f.gid)["projectDelivery"]
        self.assertEqual(status["ownerReturn"], dict(status="available", remaining=1))
        for auth in (None, "Bearer test-engineer", "Bearer test-reviewer"):
            f.post("return", self.payload, auth=auth, status=403)
        f.post("return", self.payload, origin="http://elsewhere", status=403)
        f.post("return", dict(self.payload, goal=f.gid), status=400)
        for changed in (dict(action="accept"), dict(capsuleSha256="0"*64), dict(reason="  "),
                        dict(reason="a"*481), dict(reason="abc\x00"), dict(reason=["换颜色"])):
            f.post("return", dict(self.payload, **changed), status=409)
        self.assertEqual(self.counts(), (1, 1, 0))
        args = dict(self.payload, action="close")
        returned = f.post("return", args)
        view = returned["projectDelivery"]
        self.assertTrue(view["verified"])
        self.assertFalse(view["accepted"])
        self.assertNotIn("progress", view)
        decision = view["ownerReturn"]
        self.assertEqual(decision["status"], "returned")
        self.assertEqual(decision["reason"], REASON)
        self.assertNotIn("nextGoal", decision)
        self.assertEqual(f.post("return", args)["projectDelivery"]["ownerReturn"], decision)
        f.post("return", self.payload, status=409)
        f.post("accept", f.body, status=409)
        f.no_acceptance()
        self.assertEqual(self.counts(), (1, 1, 1))
        again = f.open_host(f.work)
        self.assertEqual(again.view(f.gid)["projectDelivery"]["ownerReturn"], decision)
        f.post("accept", f.body, host=again, status=409)

    def test_rework_restarts_with_original_and_feedback_not_approval(self):
        f = self.f
        f.verify()
        original = f.host.view(f.gid)["development"]["original"]
        # Before commit, registration and the owner's decision both roll back.
        with mock.patch.object(development_intake, "_register", side_effect=OSError):
            f.post("return", self.payload, status=503)
        self.assertEqual(self.counts(), (1, 1, 0))
        # After commit, neither the response nor the goal directory has been sent.
        with mock.patch("stage_e.owner_return._publish", side_effect=OSError):
            f.post("return", self.payload, status=503)
        self.assertEqual(self.counts(), (2, 2, 1))
        f.post("accept", f.body, status=409)
        f.no_acceptance()
        host = f.open_host(f.work)
        old = f.post("return", self.payload, host=host)
        decision = old["projectDelivery"]["ownerReturn"]
        self.assertEqual(decision["reason"], REASON)
        gid = decision["nextGoal"]
        self.assertNotEqual(gid, f.gid)
        self.assertEqual(f.post("return", self.payload, host=host)["projectDelivery"]["ownerReturn"], decision)
        f.post("return", dict(self.payload, reason="另一项决定"), host=host, status=409)
        self.assertEqual(self.counts(), (2, 2, 1))
        self.assertTrue(f.post("goals", dict(text="另一件事", requestId="unrelated"),
                               host=host, status=409)["orderLimitReached"])
        self.assertEqual(f.post("goals", dict(text=original, requestId="same"),
                                host=host)["id"], gid)
        child = host.view(gid)
        self.assertEqual(child["development"]["returnOf"], dict(goal=f.gid,reason=REASON))
        self.assertEqual(child["development"]["original"], original)
        self.assertFalse(child["projectDelivery"]["verified"])
        queue = host.changes.queue
        queue._step(gid)
        copy = f.home/"returned"
        order = engineering.checkout(f.data, gid, f.author, copy)
        self.assertEqual(order["afterReturn"]["capsule"], f.body["capsuleSha256"])
        self.assertEqual(order["afterReturn"]["reason"], REASON)
        self.assertIsNone(order["previous"])  # Different from a functional reviewer's return.
        self.assertEqual((copy/"one.txt").read_bytes(), b"after\n")
        self.assertEqual((copy/"two.txt").read_bytes(), b"before\n")
        notes = dict(understanding="本人退回", rationale="保留空格", acceptance=["比对两行"])
        with self.assertRaisesRegex(ValueError, "没有改动"):
            engineering.submit(f.data, gid, f.author, digest(order), copy, notes)
        target = "after\n  新说明\n".encode()
        (copy/"one.txt").write_bytes(target)
        engineering.submit(f.data, gid, f.author, digest(order), copy, notes)
        queue._step(gid)
        checked = f.home/"checked-again"
        audit = f.data, gid, f.reviewer
        ref, trial = project_review.inspect(*audit, f.src, checked)
        self.assertNotEqual(ref, f.trial)
        self.assertEqual(trial["submission"]["afterReturn"], order["afterReturn"])
        self.assertEqual(trial["original"], original)
        altered = dict(order["afterReturn"],reason="篡改退回原话")
        with self.assertRaises(ValueError):
            work_order.check_trial(dict(trial,submission=dict(trial["submission"], afterReturn=altered)))
        self.assertEqual(host.view(gid)["development"]["phase"], "trial")
        self.assertFalse((host.workbench.gdir(gid)/"decision-1.json").exists())
        self.assertEqual((checked/"one.txt").read_bytes(),target)
        log = f.home/"again.txt"
        log.write_bytes((checked/"one.txt").read_bytes())
        project_review.decide(*audit, ref, checked, "pass", "临时夹具保留了缩进", ["逐字节检查"], [log])
        queue._step(gid)
        first = f.gid
        f.gid = gid
        self.assertEqual(f.post("advance", {}, host=host)["status"], "awaiting_review")
        self.assertEqual(project_review.settle(*audit, ref, checked), (True, 1))
        second = f.post("advance", {}, host=host)
        self.assertNotEqual(second["capsuleIntegrity"], f.body["capsuleSha256"])
        self.assertEqual(f.post("verify", {}, host=host)["verdict"], "PASS")
        self.assertEqual(host.view(gid)["projectDelivery"]["ownerReturn"]["remaining"], 0)
        new = dict(capsuleSha256=second["capsuleIntegrity"])
        f.post("accept", f.body, host=host, status=409)
        self.assertTrue(f.post("return", dict(self.payload, **new), host=host, status=409)["orderLimitReached"])
        self.assertTrue(f.post("accept", new, host=host)["projectDelivery"]["accepted"])
        f.post("return", dict(self.payload, **new, action="close"), host=host, status=409)
        self.assertFalse(host.view(first)["projectDelivery"]["accepted"])
        self.assertEqual(self.counts(), (2, 2, 1))
        self.assertEqual((f.src/"one.txt").read_bytes(),b"before\n")
