"""Read-only learning checks. All approvals below belong to throwaway QA orders."""
from base64 import b64encode
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from batch2_protocol import Refusal
from . import handoff, learning_check as check, reuse_grant, test_engineering_acceptance, test_text_commission_qa as qa
from .local_project import _publish
from .project_shelf import Shelf


class Counts(TestCase):
    def test_only_related_distinct_groups_and_distinct_files(self):
        groups = [frozenset(names) for names in ("ab", "ab", "bc", "de")]
        self.assertEqual(check._counts(set("acf"), groups),
                         dict(status="compared", changed=3, groups=2, inside=2, unchanged=1, outside=1))
        self.assertEqual(check._counts({"f"}, groups),
                         dict(status="unavailable", changed=1, groups=0, inside=0, unchanged=0, outside=0))

    def test_no_caller_supplied_evidence(self):
        goal = "g-" + "1" * 10
        for body in [None, {}, {"capsuleSha256": True}, {"capsuleSha256": "0"*64, "files": ["a"]}]:
            with self.assertRaises(ValueError):
                check.compare(None, goal, body)
        with self.assertRaises(Refusal):
            check.compare(SimpleNamespace(), goal, {"capsuleSha256": "0"*64})

    def test_only_pinned_and_still_active(self):
        rev, other = "a"*64, "b"*64
        site = SimpleNamespace(goal="current", mandate=dict(fileComparisons=[rev], team={}))
        manager = SimpleNamespace(mandate=lambda goal: dict(team={}))
        rows = [("old", rev, "request"), ("later", other, "not-pinned")]
        with mock.patch.object(reuse_grant, "active", side_effect=[rows, []]), \
                mock.patch.object(check.engineering, "_links", return_value=["x", "y"]) as read:
            self.assertEqual(check._groups(manager, site), set())
            read.assert_called_once_with(site, rev)
        with mock.patch.object(reuse_grant, "active", return_value=rows), \
                mock.patch.object(check.engineering, "_links", side_effect=ValueError):
            self.assertEqual(check._groups(manager, site), set())


class Installed(qa.Commission):
    test_unedited_page_break = test_resume_until_receipts = None
    post = test_engineering_acceptance.EngineeringAcceptance.post

    @classmethod
    def setUpClass(cls):
        # The real review mandate excludes projects under /dev (including /dev/shm).
        with mock.patch.object(qa, "TemporaryDirectory", partial(TemporaryDirectory, dir="/tmp")):
            super().setUpClass()

    def setUp(self):
        # Use the two-order host and the real installed local-text roles.
        self.assertEqual(Path(handoff.__file__).read_bytes(),
                         (self.seal.root/"backend/stage_e/handoff.py").read_bytes())
        self.enterContext(mock.patch.object(handoff, "REPO", self.seal.root))
        files = {"a.txt": b"red blue\n", "b.txt": b"red\n", "c.txt": b"blue\n"}
        shelf = Shelf(self.profile, "a"*32, lambda: True)
        shelf.programs = self.people
        form = dict(title="比对测试", orders=2, **self.people, files=[
            dict(path=k, size=len(v), sha256=sha256(v).hexdigest()) for k, v in files.items()])
        self.plan = shelf.preview(form)
        self.data = shelf.create(form, self.plan["preview"], [b64encode(v).decode() for v in files.values()])
        self.assertTrue(self.data.resolve().is_relative_to(self.profile.parent))
        self.author = SimpleNamespace(person=self.people["engineer"])
        self.reviewer = SimpleNamespace(person=self.people["reviewer"])
        self.host = test_engineering_acceptance.EngineeringAcceptance.open_host(self, self.data/"work")
        self.f = SimpleNamespace(host=self.host, data=self.data, open=lambda: None)
        self.open()
        _publish(self.data/"work/.owner", "test"*10)
        shelf.mark_started(self.plan["id"])

    def deliver(self, word):
        v = self.post("goals", dict(text=f'把“{word}”改为“green”', requestId="check-" + word))
        gid = self.gid = v["id"]
        for _ in range(2):
            self.host.changes.queue._step(gid)
            self.service.tick()
        self.host.changes.queue._step(gid)
        for _ in range(3):
            self.assertEqual(self.host.advance(gid)["status"], "awaiting_review")
            self.service.tick()
        v = self.host.advance(gid)
        self.assertEqual(v["status"], "completed")
        result = self.post("verify", {})
        self.assertEqual(result["verdict"], "PASS", result)
        body = dict(capsuleSha256=v["capsuleIntegrity"])
        with self.assertRaises((Refusal, ValueError)):
            check.compare(self.host, gid, body)
        accepted = self.post("accept", body)
        self.assertTrue(accepted["projectDelivery"]["accepted"])
        return gid, body, accepted["projectDelivery"]["learning"]["revision"]

    def test_accepted_orders_and_withdrawal(self):
        first, body, rev = self.deliver("red")
        manager = self.host.changes
        self.assertEqual(check.compare(self.host, first, body)["status"], "unavailable")
        allowed = self.post("learning", dict(body, action="allow", revision=rev))
        revision = allowed["projectDelivery"]["learning"]["revision"]
        seen = {}
        reuse_grant.refresh(manager, seen, lambda _: None)
        self.service.tick()
        reuse_grant.refresh(manager, seen, lambda _: None)
        self.assertEqual(self.host.view(first)["projectDelivery"]["learning"]["status"], "enabled")
        second, current, _ = self.deliver("blue")
        with self.assertRaises(Refusal):
            check.compare(self.host, second, body)
        saved = [manager.wb.gdir(gid)/"acceptance.json" for gid in (first, second)]
        before = [p.read_bytes() for p in saved]
        grants = reuse_grant.active(manager)
        with mock.patch.object(self.service.engine, "invoke", side_effect=AssertionError("unexpected worker")):
            self.post("learning-check", current, auth=None, status=403)
            self.assertEqual(self.post("learning-check", current),
                             dict(version=1, goalId=second, **current, status="compared",
                                  groups=1, inside=1, unchanged=1, outside=1, changed=2))
        with mock.patch.object(self.service, "originals", return_value={}):
            self.post("learning-check", current, status=409)
        self.assertEqual(reuse_grant.active(manager), grants)
        self.gid = first
        self.post("learning", dict(body, action="stop", revision=revision))
        self.assertEqual(check.compare(self.host, second, current)["status"], "unavailable")
        self.assertEqual([p.read_bytes() for p in saved], before)
