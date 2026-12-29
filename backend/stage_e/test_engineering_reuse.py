"""Synthetic owner and operator actions only. No live project, model or external signing service."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from batch2_protocol import Refusal, digest
from verification import project_review
from . import engineering, reuse_grant, test_engineering_acceptance, work_order
from .development import Development
from .local_project import _publish, open_project
from .office import bind_discussions, bind_office


class EngineeringReuse(TestCase):
    changed = ["one.txt", "two.txt"]

    def setUp(self):
        # Use the same V9 mount, submit, test-copy, Rust and settlement helpers.
        # Give the fixture enough orders to compare pre-grant, active and stopped
        # intakes, plus an untouched source to distinguish scope from co-editing.
        f = self.case = test_engineering_acceptance.EngineeringAcceptance()
        f.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GENAI_SPANS_DB=str(f.home / "test.sqlite3"),
                                          STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.enterContext(mock.patch("stage_e.proposal_call.generate", side_effect=AssertionError("no model")))
        f.data, f.src = f.home / "data", f.home / "originals"
        f.work = f.data / "work"
        f.src.mkdir()
        for name in [*self.changed, "untouched.txt"]:
            (f.src / name).write_bytes(b"before\n")
        for role in ("engineer", "reviewer"):
            engineering.create(f.home / role, role, "test-" + role, role + "-fixture")
        f.author = engineering.Operator(f.home / "engineer", "engineer")
        f.reviewer = engineering.Operator(f.home / "reviewer", "reviewer")
        conf = engineering.settings(f.data, f.src, f.author.home / "public.json",
                                    f.reviewer.home / "public.json", 8)
        config = work_order.configuration(conf["engineer"], conf["reviewer"], conf["orders"])
        host = f.host = open_project(f.work, f.data / "samples", work_order.OBJECTIVE,
                                    organization=f.data / "organization", development=config)
        self.addCleanup(host.close)
        host.trusted_reviewer, host.rehearsal, host.approved_objective = f.reviewer.person, False, None
        auth = dict(reviewer=f.reviewer.person, manageSeats=host.scope, deliberations=host.scope,
                    rehearsal=False, development=dict(scope=host.scope, policy=config))
        _publish(f.work / "authority.json", auth)
        bind_office(host, auth)
        bind_discussions(host, auth, create=True)
        self.manager = Development(host, auth, None, create=True)
        self.manager.queue.publish = lambda event: None
        self.seen = {}
        self.events = []

    def refresh(self):
        reuse_grant.refresh(self.manager, self.seen, self.events.append)

    def learning(self, expected, view=None):
        f = self.case
        delivery = (view or f.host.view(f.gid))["projectDelivery"]
        if expected is None:
            self.assertNotIn("learning", delivery)
            self.assertEqual(reuse_grant.active(self.manager), [])
            return
        item = delivery["learning"]
        self.assertEqual(item["status"], expected)
        self.assertRegex(item["revision"], "^[0-9a-f]{64}$")
        return item["revision"]

    def accept(self, count):
        f = self.case
        f.deliver(count)
        f.verify()
        self.learning(None)
        f.post("learning", dict(f.body, action="allow", revision="0" * 64), status=403)
        f.no_acceptance()
        view = f.post("accept", f.body)
        self.assertTrue(view["projectDelivery"]["accepted"])
        self.assertFalse(view["projectDelivery"]["pending"])
        self.signed = (f.folder / "acceptance.json").read_bytes()
        self.proof = f.post("proof", dict(f.body, trial=f.trial))
        self.ledger = f.host.ports["B"].target.ledger.entries()
        self.rows = {row["experience_id"]: row for row in f.rows()}
        self.assertFalse(f.rows(candidates=False))
        return self.learning("available" if count > 1 else None, view)

    def preserved(self, *, confirmed=False):
        f = self.case
        self.assertEqual((f.folder / "acceptance.json").read_bytes(), self.signed)
        self.assertEqual(f.post("proof", dict(f.body, trial=f.trial)), self.proof)
        self.assertEqual(f.host.ports["B"].target.ledger.entries(), self.ledger)
        current = {row["experience_id"]: row for row in f.rows()}
        self.assertEqual(current.keys(), self.rows.keys())
        self.assertEqual(len(f.rows(candidates=False)), int(confirmed))
        for eid, initial in self.rows.items():
            if confirmed and "handoff.engineering" in initial["applies_to"]:
                self.assertEqual(current[eid], dict(initial, status="confirmed", updated_at=current[eid]["updated_at"]))
            else:
                self.assertEqual(current[eid], initial)

    def issue(self, label):
        """Leave f.gid on the accepted source order for subsequent V9 decisions."""
        f = self.case
        view = f.post("goals", dict(text=f"测试订单 {label}，继续检查第一份文件。", requestId=label))
        gid = view["id"]
        self.assertNotEqual(gid, f.gid)
        self.manager.queue._step(gid)
        return gid

    def checkout(self, label, *, issued=None):
        f = self.case
        gid = issued or self.issue(label)
        order = engineering.checkout(f.data, gid, f.author, f.home / label)
        self.assertEqual(order["round"], 1)
        self.assertIsNone(order["previous"])
        self.assertEqual(set(order["sources"]), {*self.changed, "untouched.txt"})
        return gid

    def guidance(self, gid):
        return engineering.guidance(self.case.data, gid, self.case.author)

    def allow(self, revision):
        f = self.case
        body = dict(f.body, action="allow", revision=revision)
        f.post("learning", body, auth=None, status=403)
        f.post("learning", dict(body, capsuleSha256="0" * 64), status=409)
        f.post("learning", dict(body, revision="0" * 64), status=409)
        self.assertEqual(reuse_grant.active(self.manager), [])
        waiting = self.learning("waiting", f.post("learning", body))
        self.assertNotEqual(waiting, revision)
        f.post("learning", body, status=409)
        (goal, current, rid), = reuse_grant.active(self.manager)
        self.assertEqual((goal, current), (f.gid, waiting))
        request = f.host.root / "reuse-requests" / (rid + ".json")
        self.assertEqual(sha256(request.read_bytes()).hexdigest(), rid)
        fields = json.loads(request.read_bytes())
        self.assertEqual(fields["protocol"], work_order.REUSE)
        self.assertEqual((fields["unit"], fields["trial"], fields["receipt"]),
                         ("handoff.engineering", f.trial, f.submission))
        sources = {row["path"]: row["sha256"] for row in self.manager.base["inventory"]}
        self.assertEqual(fields["files"], sorted(digest([self.manager.ref, name, sources[name]])
                                                for name in self.changed))
        for private in (*sources, self.manager.mandate(f.gid)["body"]["text"], "checks.txt", "rawLogs"):
            self.assertNotIn(private, request.read_text())
        self.assertFalse(request.with_suffix(".sig").exists())
        self.assertFalse(f.rows(candidates=False))
        return rid

    def test_single_file_never_offers_links(self):
        f = self.case
        self.accept(1)
        f.post("learning", dict(f.body, action="allow", revision="0" * 64), status=403)
        self.learning(None)
        self.assertEqual(self.guidance(self.checkout("single")), [])
        self.preserved()

    def test_reject_excludes_new_orders(self):
        f = self.case
        rid = self.allow(self.accept(2))
        args = (f.data, f.gid, f.reviewer, rid)
        project_review.confirm_links(*args, sign=True, reject=True)
        self.refresh()
        self.learning("rejected")
        with self.assertRaises((ValueError, Refusal)):
            project_review.confirm_links(*args, sign=True)
        self.assertEqual(self.guidance(self.checkout("after-rejection")), [])
        self.preserved()

    def test_only_current_approved_links_withdraw_live_and_do_not_backfill(self):
        f = self.case
        revision = self.accept(2)
        unclaimed = self.issue("unclaimed")
        before = self.checkout("before-grant")
        self.assertEqual(self.guidance(before), [])
        rid = self.allow(revision)
        engineering.create(f.home / "other", "reviewer", "other-test-reviewer", "other-fixture")
        other = engineering.Operator(f.home / "other", "reviewer")
        for person, request in ((other, rid), (f.author, rid), (f.reviewer, "0" * 64)):
            with self.assertRaises((ValueError, Refusal)) as failure:
                project_review.confirm_links(f.data, f.gid, person, request, sign=True)
            self.assertNotIn(str(f.home), str(failure.exception))
        args = (f.data, f.gid, f.reviewer, rid)
        preview = project_review.confirm_links(*args)
        self.assertEqual(preview, dict(request=rid, files=self.changed, submitted=False))
        self.refresh()
        self.learning("waiting")
        waiting = self.checkout("waiting")
        self.assertEqual(self.guidance(waiting), [])
        self.assertEqual(f.rows(candidates=False), [])

        signed = project_review.confirm_links(*args, sign=True)
        self.assertEqual(signed, dict(preview, submitted=True))
        self.assertFalse(f.rows(candidates=False))
        unconfirmed = self.checkout("signed-but-unconfirmed")
        self.assertEqual(self.guidance(unconfirmed), [])
        self.refresh()
        enabled = self.learning("enabled")
        self.assertEqual(self.guidance(before), [])
        self.assertEqual(self.guidance(waiting), [])
        self.assertEqual(self.guidance(self.checkout("unclaimed", issued=unclaimed)), [])
        self.assertEqual(self.guidance(unconfirmed), [])
        active = self.checkout("enabled")
        self.assertEqual(self.guidance(active), [self.changed])
        with self.assertRaises((ValueError, Refusal)):
            engineering.guidance(f.data, active, f.reviewer)
        # Changing even the untouched third file breaks the snapshot. This
        # optional hint must disappear without obstructing the pending job.
        path = f.data / "samples/untouched.txt"
        old = path.read_bytes()
        try:
            path.write_bytes(b"another snapshot")
            self.assertEqual(self.guidance(active), [])
        finally:
            path.write_bytes(old)
        self.assertEqual(self.guidance(active), [self.changed])
        self.preserved(confirmed=True)
        confirmed = f.rows()
        self.refresh()
        self.assertEqual(self.learning("enabled"), enabled)

        stop = dict(f.body, action="stop", revision=enabled)
        f.post("learning", dict(stop, revision=revision), status=409)
        self.assertEqual(self.guidance(active), [self.changed])
        self.learning("disabled", f.post("learning", stop))
        self.assertEqual(self.guidance(active), [])
        self.assertEqual(self.guidance(self.checkout("after-stop")), [])
        self.assertEqual(reuse_grant.active(self.manager), [])
        self.assertEqual(f.rows(), confirmed)
        self.preserved(confirmed=True)
