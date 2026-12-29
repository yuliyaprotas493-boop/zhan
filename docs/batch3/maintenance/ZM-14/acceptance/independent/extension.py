"""Cross-check watch notifications, other disposable reviewer, interrupted delivery and tampering."""
from independent import Independent, fixtures, reviews, audit, Site, altered, REFUSED, encode, parse, sha
from unittest import mock
import os
import unittest

class Supplemental(Independent):
    def test_16_queue_announces_without_dispatch(self):
        self.interrupted()
        f=self.f
        f.queue._step(f.goal)
        self.assertTrue(f.queue.awaiting_replies([f.goal]))
        events=[]
        f.queue.publish=events.append
        self.valid(self.submit())
        self.assertFalse(f.queue.awaiting_replies([f.goal]))
        with mock.patch.object(f.queue,"_draft",side_effect=AssertionError("unexpected new draft")):
            f.queue.scan()
            self.assertIn(dict(goalId=f.goal),events)
            count=len(events)
            f.queue.scan()
            self.assertEqual(len(events),count)
        self.assertNotIn("等待",f.host.view(f.goal)["statusLabel"])
        self.unreleased()

    def test_17_another_disposable_reviewer(self):
        self.interrupted()
        foreign=fixtures.ReviewMeterQA()
        self.addCleanup(foreign.doCleanups)
        foreign.setUp()
        self.assertNotEqual(self.f.reviewer.person,foreign.case.reviewer.person)
        self.assertEqual(self.f.reviewer.role,foreign.case.reviewer.role)
        self.deny(a=(*self.a[:2],foreign.case.reviewer,*self.a[3:]))
        self.unreleased()

    def test_18_changed_assignment_after_local_save(self):
        self.mutate_during_sync(lambda t:t.assignments[1])

    def test_19_changed_notice_after_local_save(self):
        self.mutate_during_sync(lambda t:t.notices[0])

    def test_20_unacknowledged_remote_publish(self):
        from verification import review_trial
        self.interrupted()
        remote=self.notices[1]
        original=review_trial._new_file
        def fail_after_remote(path,raw):
            value=original(path,raw)
            if path==remote:
                raise OSError("explicit interruption after remote publish")
            return value
        f=self.f
        with mock.patch.object(f.reviewer,"authorize",wraps=f.reviewer.authorize) as signer:
            with mock.patch.object(review_trial,"_new_file",side_effect=fail_after_remote),self.assertRaises(OSError):
                self.submit()
            local_saved=self.notices[0].read_bytes()
            self.assertEqual(remote.read_bytes(),local_saved)
            self.assertEqual(self.valid(self.submit()),local_saved)
            self.assertEqual(signer.call_count,1)

    def test_21_journal_must_be_complete_plan(self):
        self.interrupted()
        plan=parse(self.plan.read_bytes())
        for blob in [encode({k:v for k,v in plan.items() if k!="requests"}),
                     encode(dict(plan, calls=True)),encode(dict(plan, extra=True)),
                     encode(dict(plan, engine="0"*64)),encode(dict(plan, maxTotal=1)),
                     encode(dict(plan, checks="0"*64))]:
            with self.subTest(filelength=len(blob)),altered(self.plan,blob):
                self.deny(plan_sha256=sha(blob))
        self.unreleased()

    def test_22_replay_rechecks_all_data(self):
        self.interrupted()
        before=self.valid(self.submit())
        with mock.patch.object(self.f.reviewer,"authorize",side_effect=AssertionError("re-sign")):
            for path in [self.plan,*self.assignments,self.f.log,self.f.reviewer.home/"STOP", self.a[-1],
                         self.q.result,self.q.claim/"complete", self.q.paths(".context")[1]]:
                with self.subTest(replay=path.name),altered(path,b"altered"):
                    self.deny()
                    self.assertEqual(self.notices[0].read_bytes(),before)
                    self.assertEqual(self.notices[1].read_bytes(),before)
            self.assertEqual(self.valid(self.submit()),before)
        self.unreleased()

    def test_23_missing_claim_and_input(self):
        self.interrupted()
        q=self.q
        backup=q.claim.with_name("claim-backup")
        q.claim.rename(backup)
        try:
            self.deny()
            self.assertFalse(q.claim.exists())
        finally:
            backup.rename(q.claim)
        self.unreleased()

    def test_24_original_enginedir_replaced_while_verifying(self):
        self.interrupted()
        def switch(engine):
            engine.rename(engine.with_name("old-engine"))
            engine.mkdir()
            return {"fingerprint":audit.assets.FINGERPRINT}
        with mock.patch.object(audit.assets,"verify",side_effect=switch):
            self.deny()
        self.unreleased()

if __name__=="__main__":
    methods=[name for name in Supplemental.__dict__ if name.startswith("test_")]
    suite=unittest.TestSuite(Supplemental(name) for name in sorted(methods))
    outcome=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not outcome.wasSuccessful())
