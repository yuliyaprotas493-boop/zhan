"""Read-only retraction projection, on the existing isolated verdict suite's sample.

The sample has one prior confirmation plus a distinct member review fact.
No new signer, retraction signature, user acceptance, inference or live project.
"""
from contextlib import closing
from hashlib import sha256
import json
from unittest import TestCase, mock

from batch2_protocol import Refusal, digest
from . import development_recall, experience_verdict as verdict, reuse_grant as grant
from . import reuse_history as history, test_experience_verdict


class PermissionHistory(TestCase):
    def test_read_existing_allow_stop_allow_series_and_reject_an_unrelated_request(self):
        # The existing isolated transport fixture has no reviewer key or signature.
        from .test_reuse_grant import ReuseGrantTests
        sample=ReuseGrantTests()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        self.addCleanup(sample.tearDown)
        sample.test_stale_cross_goal_and_extra_fields_are_not_permissions()
        manager=sample.case.manager
        head=grant._head(manager,sample.goal)
        path,=sample.folder.glob("*.json")
        req=json.loads(path.read_bytes())
        self.assertEqual(head[1],path.stem)
        self.assertEqual(head[-1],1)
        history._owner_log(manager,req,head)
        self.assertRaises(Refusal,history._owner_log,manager,dict(req,goal=sample.other),head)
        self.assertRaises(Refusal,history._owner_log,manager,dict(req,grant=digest("another")),head)
        self.assertRaises(Refusal,history._owner_log,manager,req,(*head[:3],0))
        self.assertEqual(grant._head(manager,sample.goal),head)
        sample.apply.assert_not_called()
        sample.verify.assert_not_called()


class RetractionHistory(TestCase):
    def setUp(self):
        sample = self.case = test_experience_verdict.VerdictTests()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        self.enterContext(mock.patch.object(sample,"sign",side_effect=AssertionError("no new signatures")))
        sample.test_retraction_disables_readback_and_reapplication()
        self.req, self.source, self.evidence = verdict._signed(sample.m,sample.req,sample.sig)
        self.iid = verdict._guard(sample.m,self.req,sample.m.check)
        with closing(sample.db._connect()) as db:
            self.duty, = db.execute("SELECT assignment_id FROM assignments WHERE authority_ref='test-withdraw'").fetchone()
        self.enterContext(mock.patch.object(verdict,"apply",side_effect=AssertionError("read attempted write")))

    def close_review(self):
        # The old test stops before closing the second temporary task. No new decision.
        self.case.db.end_assignment(self.duty,reason_ref="test-withdraw")

    def facts(self):
        return history._records(self.case.m,self.req,self.iid,self.case.spec,self.source,self.evidence)

    def snapshot(self):
        with closing(self.case.db._connect()) as db:
            return digest(list(db.iterdump()))

    def test_separate_closed_review_does_not_restore_authority(self):
        self.assertRaises(Refusal,self.facts)  # The retraction task is not yet closed.
        self.close_review()
        before = self.snapshot()
        facts = self.facts()
        self.assertEqual(set(facts),{"confirmedMs","retractedMs","retractionTag"})
        self.assertGreaterEqual(facts["retractedMs"],facts["confirmedMs"])
        self.assertRegex(facts["retractionTag"],"^[0-9a-f]{12}$")
        self.assertNotEqual(self.case.db.experience_review_target(self.case.eid),self.req["target"])
        self.assertEqual(self.facts(),facts)
        self.assertRaises(Refusal,self.case.run_action,verdict.verify)
        self.assertRaises(Refusal,development_recall._confirmed,self.case.db,self.case.goal,self.case.eid,self.case.spec)
        self.assertEqual(self.snapshot(),before)

    def test_flag_or_previous_approval_alone_cannot_prove_retraction(self):
        self.close_review()
        with closing(self.case.db._connect()) as db:
            db.execute("DELETE FROM experience_reviews WHERE decision='retract'")
        self.assertRaises((ValueError, Refusal),self.facts)
        self.assertRaises(Refusal,self.case.run_action,verdict.verify)

    def test_changed_original_or_second_record_is_not_verified(self):
        self.close_review()
        changes = [
            ("experience_reviews","confidence_bps=1","decision='confirm'"),
            ("experience_reviews","reason_ref=NULL","decision='retract'"),
            ("experience_reviews","at=1","decision='retract'"),
            ("responsibility_facts","outcome='accepted'","outcome='rejected'"),
            ("responsibility_facts","detail_json='{}'","outcome='rejected'"),
            ("responsibility_facts","evidence_json='[]'","outcome='rejected'"),
            ("responsibility_facts","evidence_json='[]'","event_type='review' AND outcome='accepted'"),
            ("responsibility_facts","late=1","outcome='rejected'"),
            ("assignments","scope_json='[]'","authority_ref='test-withdraw'"),
            ("assignments","status='revoked'","authority_ref='test-withdraw'"),
            ("member_events","detail_json='{}'","event_type='ended' AND source_ref='test-withdraw'"),
            ("experiences","method='changed'","status='retracted'"),
        ]
        with closing(self.case.db._connect()) as db:
            for table, update, predicate in changes:
                with self.subTest(update=update,predicate=predicate):
                    row, = db.execute(f"SELECT rowid,* FROM {table} WHERE {predicate}")
                    self.assertEqual(db.execute(f"UPDATE {table} SET {update} WHERE rowid=?",(row[0],)).rowcount,1)
                    self.assertRaises((ValueError, Refusal),self.facts)
                    field = update.partition("=")[0]
                    db.execute(f"UPDATE {table} SET {field}=? WHERE rowid=?",(row[field],row[0]))
                    self.assertTrue(self.facts())

    def test_missing_full_request_is_blocked_without_a_verdict(self):
        self.close_review()
        sample=self.case
        head=(digest("stop"),sha256(grant.serialized(sample.req)).hexdigest(),sample.req["grant"],0)
        mandate=sample.m.mandate(sample.goal)
        state=dict(accepted=True,verified=True,pending=False,learningEvidence={"verdict":"confirmed"})
        with mock.patch.object(grant,"_bound",side_effect=Refusal("ineligible")), \
             mock.patch.object(grant,"_head",return_value=head), \
             mock.patch.object(sample.m.wb,"meta",return_value={}), \
             mock.patch.object(history.learning,"_accepted",return_value=mandate):
            grant.describe(sample.m,sample.goal,{self.iid:sample.spec},state)
        self.assertEqual(state["learning"],dict(status="blocked",revision=head[0]))
        self.assertNotIn("learningEvidence", state)
        self.assertNotIn(self.req["seat"]["holder"],json.dumps(state))

    def test_unrelated_permission_failure_does_not_claim_a_retraction(self):
        sample=self.case
        state=dict(accepted=True,verified=True,pending=False)
        with mock.patch.object(grant,"_bound",side_effect=Refusal("ineligible")), \
             mock.patch.object(grant,"_head",return_value=None):
            grant.describe(sample.m,sample.goal,{self.iid:sample.spec},state)
        self.assertNotIn("learning",state)
