"""One original file group followed across independently checked local-text orders."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import TestCase, mock

from batch2_protocol import Refusal
from . import learning_check as check, reuse_grant, test_learning_check


class Scope(TestCase):
    def test_exact_request_only(self):
        goal = "g-" + "1"*10
        body = dict(capsuleSha256="c"*64, revision="a"*64)
        for invalid in (None, {}, dict(body, sampled=1), dict(body, files=[]), dict(body, revision=True),
                        dict(body, revision="a"*63), dict(body, capsuleSha256="c"*64+"\n")):
            with self.assertRaises(ValueError):
                check.followup(None, goal, invalid)
        for host in (SimpleNamespace(), SimpleNamespace(changes=SimpleNamespace(
                commissioned=True, local_text=True), rehearsal=True)):
            with self.assertRaises(Refusal):
                check.followup(host, goal, body)

    def test_count_unavailable_in_five_order_window(self):
        def newest_first():
            yield from ("complete", "partial", "none", "unavailable", "partial")
            self.fail("must not inspect a sixth job")

        self.assertEqual(check._summary(newest_first()),
                         dict(sampled=5, complete=1, partial=2, none=1, unavailable=1))

    def test_one_group_even_if_other_groups_were_offered(self):
        changed = {"a", "b", "c"}
        self.assertEqual(check._overlap({"a", "b"}, changed), "complete")
        self.assertEqual(check._overlap({"b", "d"}, changed), "partial")
        self.assertEqual(check._overlap({"d", "e"}, changed), "none")


class Installed(test_learning_check.Installed):
    """Set ZHAN_QA_PACKAGE to use the installed editor and independent auditor."""
    test_accepted_orders_and_withdrawal = None

    def test_follow_one_revision(self):
        first, original, initial = self.deliver("red")
        manager = self.host.changes

        def change(action, revision):
            result = self.post("learning", dict(original, action=action, revision=revision))
            return result["projectDelivery"]["learning"]["revision"]

        route = "learning-followup"
        revision = change("allow", initial)
        body = dict(original, revision=revision)
        self.post(route, body, status=403)  # Still waiting for the auditor.
        seen = {}
        reuse_grant.refresh(manager, seen, manager.queue.publish)
        self.service.tick()
        reuse_grant.refresh(manager, seen, manager.queue.publish)
        empty = dict(version=1, goalId=first, **body, sampled=0, complete=0, partial=0, none=0, unavailable=0)
        self.assertEqual(self.post(route, body), empty)

        second, other, _ = self.deliver("blue")
        self.gid = first
        self.post(route, body, auth=None, status=403)
        self.post(route, dict(other, revision=revision), status=403)
        self.post(route, dict(body, files=["a.txt"]), status=409)
        saved = [manager.wb.gdir(gid)/"acceptance.json" for gid in (first, second)]
        before = [path.read_bytes() for path in saved]
        grants = reuse_grant.active(manager)
        with mock.patch.object(self.service.engine, "invoke", side_effect=AssertionError("unexpected worker")):
            self.assertEqual(self.post(route, body), dict(empty, sampled=1, partial=1))
            # Keep the actual receipt and its position. Lose only one test output.
            output = manager.wb.gdir(second)/"files"/"work"/second/"candidate/a.txt"
            held = output.with_suffix(".hold")
            output.rename(held)
            try:
                self.assertEqual(self.post(route, body), dict(empty, sampled=1, unavailable=1))
            finally:
                held.rename(output)
        self.assertEqual(reuse_grant.active(manager), grants)
        self.assertEqual([path.read_bytes() for path in saved], before)

        # Stop through the owner mount after a real comparison but before release.
        outcome = check._outcome
        stopped = []
        def interrupt(*args):
            result = outcome(*args)
            with ThreadPoolExecutor(max_workers=1) as pool:
                stopped.append(pool.submit(change, "stop", revision).result(timeout=30))
            return result
        with mock.patch.object(check, "_outcome", side_effect=interrupt):
            self.post(route, body, status=403)
        self.post(route, body, status=403)
        latest = change("allow", stopped[0])
        self.assertNotEqual(revision, latest)
        self.post(route, body, status=403)
        self.assertEqual(self.post(route, dict(body, revision=latest)), dict(empty, revision=latest))
        change("stop", latest)
