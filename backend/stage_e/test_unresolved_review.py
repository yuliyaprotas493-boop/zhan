"""Real order/appointment files with a disposable signer and a failing inference stub."""
from unittest import TestCase, mock

from verification import engineering_judgement as audit, project_review as reviews
from verification import review_context as context, review_meter as meter
from verification.review_sources import checksum, encode, parse
from . import test_review_meter_qa as base, work_order


class InterruptedReview(TestCase):
    def setUp(self):
        fix=self.fix=base.ReviewMeterQA()
        self.addCleanup(fix.doCleanups)
        fix.setUp()
        self.site=fix.case
        with mock.patch.object(audit.local,"generate",side_effect=TimeoutError) as stub:
            with self.assertRaises(TimeoutError):
                reviews.adjudicate(*fix.args,engine=fix.engine,limit=1)
            stub.assert_called_once()
        self.local,self.remote=fix.paths(".unresolved")
        self.plan=fix.claim/"plan.json"
        self.claim,self.published=fix.paths(".assigned")
        self.kw=dict(engine=fix.engine,assignment_sha256=checksum(self.claim.read_bytes()),
                     plan_sha256=checksum(self.plan.read_bytes()),confirm_stopped=True)
        self.snapshot={p:p.read_bytes() for p in
                       (self.plan,self.claim,self.published,fix.local/"review-input.json")}
        self.addCleanup(self.check_closed)

    def check_closed(self):
        self.fix.no_release()
        self.assertEqual({p.name for p in self.fix.claim.iterdir()},{"plan.json"})
        for path,data in self.snapshot.items():
            self.assertEqual(path.read_bytes(),data)

    def report(self,**kwargs):
        return reviews.report_unresolved(*self.fix.args,**(self.kw|kwargs))

    def view(self):
        self.site.queue._step(self.site.goal)
        return self.site.host.view(self.site.goal)

    def test_consent_and_unknown_are_separate_from_waiting(self):
        from .work_site import Site
        self.assertEqual(self.view()["statusLabel"],"等待独审回执")
        self.assertEqual(Site(self.site.data,self.site.goal).pending_progress(),
                         dict(round=1,step="reviewClaimed"))
        for change in (dict(confirm_stopped=1),dict(confirm_stopped=False),dict(plan_sha256="f"*64),
                       dict(assignment_sha256=self.kw["plan_sha256"])):
            with self.subTest(change=change),self.assertRaises(base.REFUSED):
                self.report(**change)
        self.assertFalse(self.local.exists() or self.remote.exists())
        self.assertEqual(self.report(),dict(status="unresolved",trial=self.fix.args[3],
                                            decision="unknown",remainingCalls=0))
        signed=parse(self.local.read_bytes())
        self.assertEqual(self.remote.read_bytes(),encode(signed))
        work_order.verify(self.site.reviewer.person,signed["record"],signed["signature"])
        self.assertEqual(set(signed["record"]),{"request","protocol","assignment","plan","inputs"})
        self.assertEqual(signed["record"]["protocol"],context.UNRESOLVED)
        self.site.close()
        self.site.open()
        with mock.patch.object(self.site.reviewer,"authorize",side_effect=AssertionError("resigned")):
            self.report()
        task=self.view()
        self.assertEqual(task["statusLabel"],"独审结果未知")
        self.assertEqual(Site(self.site.data,self.site.goal).pending_progress(),
                         dict(round=1,step="reviewUnresolved"))
        detail=task["development"]
        self.assertEqual(detail["unresolvedReview"],dict(attempt=1))
        self.assertFalse(set(detail)&{"reviewUsage","roundReviews","nonconformingReview","insufficientReview"})
        self.assertIn("实际用量未知",detail["summary"])
        self.assertFalse(task["projectDelivery"]["verified"])
        with base.altered(self.site.folder/"development-paused",b""):
            paused=self.site.host.view(self.site.goal)
            self.assertTrue(paused["paused"])
            self.assertEqual((paused["status"],paused["development"]["phase"]),("paused","paused"))
            self.assertEqual(paused["development"]["unresolvedReview"],dict(attempt=1))
        self.assertEqual(self.view()["statusLabel"],"独审结果未知")

    def test_interrupted_write_rechecks_inputs_and_never_resigns(self):
        publish=meter.publish_once
        def cut(path,payload):
            if path==self.remote:
                raise OSError("handoff interrupted")
            publish(path,payload)
        with mock.patch.object(meter,"publish_once",side_effect=cut),self.assertRaises(OSError):
            self.report()
        statement=self.local.read_bytes()
        self.assertFalse(self.remote.exists())
        with mock.patch.object(self.site.reviewer,"authorize",side_effect=AssertionError("resigned")):
            for path,data in ((self.fix.result,b"{}"),(self.site.log,b"other"),
                              (self.site.work/"DEVELOPMENT_REVOKED",b""),(self.published,None)):
                with base.altered(path,data),self.assertRaises(base.REFUSED):
                    self.report()
                self.assertFalse(self.remote.exists())
            self.report()
        self.assertEqual(self.remote.read_bytes(),statement)
        with base.altered(self.local,None),self.assertRaises(base.REFUSED):
            self.report()

    def test_reject_damaged_or_existing_construction_without_signing(self):
        with mock.patch.object(self.site.reviewer,"authorize",side_effect=AssertionError("signed")):
            for data in (b"{}",b"[]",b'{"status":"running"}',b'{"status":"completed"}'):
                with base.altered(self.site.folder/"meta.json",data),self.assertRaises(ValueError):
                    self.report()
        self.assertFalse(self.local.exists() or self.remote.exists())

    def test_no_decision_even_if_partial_result_or_context_appears(self):
        for path in (self.fix.result,self.fix.claim/"complete",self.fix.claim/"sidecar",
                     *self.fix.paths(".context"),*self.fix.paths(".assigned-addendum"),
                     *self.fix.paths(".decision"),*self.fix.paths(".nonconforming")):
            with base.altered(path,b""),self.assertRaises(base.REFUSED):
                self.report()
            self.assertFalse(self.local.exists() or self.remote.exists())
        self.report()
        with base.altered(self.remote,b"{}"):
            self.assertNotIn("unresolvedReview",self.view()["development"])
        for remaining in (self.remote,self.local):
            with base.altered(remaining,None):
                for limit in (0,1):
                    with self.assertRaises(base.REFUSED):
                        reviews.adjudicate(*self.fix.args,engine=self.fix.engine,limit=limit)
                with self.assertRaises(base.REFUSED):
                    reviews.account_review(*self.fix.args,engine=self.fix.engine,receipt_sha256="0"*64)
