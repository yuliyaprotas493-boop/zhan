"""Isolated profile projection tests. No signing, owner actions, inference or service.

Use a temporary development mandate and C ledger. The prior delivery and external
signature check are fixtures. The request binding, C closure and GET are real.
"""
from contextlib import closing
import json
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal, digest
from members.fixtures_c import MemberFixture
from members.office import change_office, office
from . import experience_verdict, reuse_grant, routes, test_development as admission
from .development_intake import _db
from .local_project import _publish
from .proposal_trace import key_for


class ReviewActivity(TestCase):
    def setUp(self):
        case = self.case = admission.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        with patch.object(admission, "ASSETS", None):
            case.setUp()
        m = self.manager = case.manager
        db = self.db = m.registry
        gid = self.gid = case.send()[1]["id"]
        seats = m.mandate(gid)["team"]
        author = self.author = seats["decision"]["holder"]
        self.reviewer = seats["review"]["holder"]
        pid, unit = m.host.scope["project_id"], "proposal-1-2"
        iid = key_for(m, gid, unit)["invocation_id"]
        task = db.assign_task(author, pid, gid, unit_ref=unit, authority_ref="fixture")
        fixture = MemberFixture()
        fixture.store = db
        receipt = fixture.receipt_fact(task, iid, runtime_id=iid, model_id=m.model)
        exp = db.propose_experience(author, pid, method="private-method", conditions="private-limit",
                                    counterexamples="private-example", evidence=receipt["evidence"],
                                    outcome="useful", applies_to=["local.code.proposal", "proposal.decision"],
                                    model_scope=m.model)
        self.eid = exp["experience_id"]

        goal = m.wb.gdir(gid)
        _publish(goal / "acceptance.json", dict(binding=dict(goal=gid, rehearsal=False), pending=False,
                                               authorExperience={iid: self.eid}))
        self.meta = dict(goalId=gid, delegation=dict(coreScope=m.host.scope, history=[]), status="completed")
        _publish(goal / "meta.json", self.meta)
        self.goal_check = self.enterContext(patch.object(m.host, "_check_goal",
                                                         side_effect=lambda g: self.assertEqual(g, gid)))
        self.source = self.enterContext(patch.object(reuse_grant.development_recall, "reviewable",
            return_value=(self.eid, dict(unit=unit, method=exp["method"], conditions=exp["conditions"]))))
        req = reuse_grant._request(m, gid)
        req.update(grant=digest("test"))
        self.revision = digest("first")
        with closing(_db(m)) as conn, conn:
            conn.execute("INSERT INTO development_reuse VALUES (?,?,?,?,?,1)",
                         (self.revision, digest("initial"), gid, digest(req), req["grant"]))
        folder = m.host.root / "reuse-requests"
        folder.mkdir()
        self.request = folder / (digest(req) + ".json")
        _publish(self.request, req)
        self.token = self.request.with_suffix(".sig")
        self.token.write_bytes(b"test" * 16)

        ref = "independent-review://fixture/" + digest(req)
        evidence = MemberFixture.evidence(ref)
        self.enterContext(patch.object(experience_verdict, "_signed", return_value=(req, ref, evidence)))
        self.enterContext(patch.object(experience_verdict, "apply", side_effect=AssertionError("GET wrote to C")))
        self.authority = "reuse." + digest(self.eid) + "." + digest(evidence)
        duty = db.assign_task(self.reviewer, pid, gid, unit_ref=unit, scope=["review"], authority_ref=self.authority)
        self.aid = duty["assignment_id"]
        fact = db.record_review(self.aid, project_id=pid, goal_ref=gid, unit_ref=unit, **req["target"],
                                verdict="accepted", source_ref=ref, evidence=evidence)
        self.fid = fact["fact_id"]

    def profile(self, mid=None):
        code, profile, _ = routes.get(self.manager.wb, routes.PREFIX + "/members/" + (mid or self.reviewer))
        self.assertEqual(code, 200)
        return profile

    def close_review(self):
        self.db.review_experience(self.eid, self.reviewer, decision="confirm",
                                  review_fact_id=self.fid, reason_ref=self.authority)
        self.assertNotIn("experienceReviews", self.profile())  # C assignment has not ended.
        self.db.end_assignment(self.aid, reason_ref=self.authority)

    def test_only_closed_review_links_to_order_without_claiming_execution(self):
        self.assertNotIn("experienceReviews", self.profile())
        self.close_review()
        row = self.profile()
        self.assertEqual(row["experienceReviews"], [dict(goalId=self.gid, count=1)])
        self.assertEqual((row["current"], row["history"], row["steps"]), ([], [], None))
        self.assertEqual(row["experiences"], dict(candidate=0, confirmed=0))
        self.assertEqual(self.profile(), row)
        self.assertNotIn("experienceReviews", self.profile(self.author))
        for private in ("private-", self.fid, self.author, self.eid, self.case.body["text"],
                        self.case.reviewer["member"], self.case.reviewer["public_key"]):
            self.assertNotIn(private, json.dumps(row, ensure_ascii=False))

    def test_changed_evidence_or_authority_omits_link(self):
        self.close_review()
        self.assertIn("experienceReviews", self.profile())
        with patch.object(self.case.host, "_check_goal", side_effect=Refusal("STALE_PLAN")):
            self.assertNotIn("experienceReviews", self.profile())
        self.source.side_effect = Refusal("CHANGED_SOURCE")
        self.assertNotIn("experienceReviews", self.profile())
        self.source.side_effect = None
        self.token.write_bytes(b"truncated")
        self.assertNotIn("experienceReviews", self.profile())
        self.token.write_bytes(b"test" * 16)
        with closing(self.db._connect()) as conn:
            conn.execute("UPDATE responsibility_facts SET evidence_json='[]' WHERE fact_id=?", (self.fid,))
        self.assertNotIn("experienceReviews", self.profile())

    def test_foreign_or_incomplete_goal_never_opens_materials(self):
        self.close_review()
        self.source.reset_mock()
        for meta in (dict(self.meta, status="running"), dict(self.meta, goalId="g-1111111111"),
                     dict(self.meta, delegation=dict(coreScope={"project_id": "foreign"}, history=[]))):
            with patch.object(self.manager.wb, "meta", return_value=meta):
                self.assertNotIn("experienceReviews", self.profile())
        self.source.assert_not_called()
        self.request.write_bytes(b"{}")
        self.assertNotIn("experienceReviews", self.profile())

    def test_stop_before_or_during_read(self):
        self.close_review()
        self.assertIn("experienceReviews", self.profile())
        with patch.object(reuse_grant, "active", return_value=[]):
            self.assertNotIn("experienceReviews", self.profile())
        with closing(_db(self.manager)) as conn, conn:
            conn.execute("INSERT INTO development_reuse SELECT ?,revision,goal,request,grant_id,0 "
                         "FROM development_reuse WHERE revision=?", (digest("stop"), self.revision))
        self.source.reset_mock()
        self.assertNotIn("experienceReviews", self.profile())
        self.source.assert_not_called()

    def test_reappointing_the_same_reviewer_is_a_new_term(self):
        self.close_review()
        for action, extra in (("release", {}), ("appoint", {"seatId": "core.review"})):
            body = dict(action=action, requestId=action, version=office(self.db, self.reviewer)["version"], **extra)
            change_office(self.db, self.reviewer, body, authorize=self.manager.check)
            self.assertNotIn("experienceReviews", self.profile())

    def test_same_holder_new_tenure_during_final_grant_check_discards_stale_profile(self):
        self.close_review()
        original = reuse_grant.active

        def reappoint(manager):
            rows = list(original(manager))
            for action, fields in (("release", {}), ("appoint", {"seatId": "core.review"})):
                body = dict(action=action, requestId=action, version=office(self.db,self.reviewer)["version"], **fields)
                change_office(self.db,self.reviewer,body,authorize=manager.check)
            return rows

        with patch.object(reuse_grant, "active", side_effect=reappoint) as check:
            code, data, _ = routes.get(self.manager.wb, routes.PREFIX + "/members/" + self.reviewer)
            check.assert_called_once()
            self.assertNotEqual(code, 200)
            self.assertNotIn("experienceReviews", data)
        self.assertNotIn("experienceReviews", self.profile())
