"""Fictional unit fixtures only. Temporary C database, in-memory per-test signer, no running instance."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from unittest import TestCase, mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from batch2_protocol import Refusal, digest
from members.fixtures_c import MemberFixture
from . import test_development as admission
from .development_recall import _confirmed
from .experience_verdict import apply, verify
from .local_project import _publish
from .proposal_trace import key_for
from .request_identity import command


class VerdictTests(TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        configure = admission.configuration

        def fixture(assets, reviewer, calls):
            reviewer["public_key"] = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
            return configure(assets, reviewer, calls)

        case = admission.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        with mock.patch.object(admission, "ASSETS", None), mock.patch.object(admission, "configuration", fixture):
            case.setUp()
        self.m = case.manager
        self.db = self.m.registry
        gid = self.goal = case.send()[1]["id"]
        team = self.m.mandate(gid)["team"]
        unit = "proposal-1-2"
        author = team["decision"]["holder"]
        pid = self.m.host.scope["project_id"]
        author_task = self.db.assign_task(author, pid, gid, unit_ref=unit, authority_ref="fixture")
        iid = key_for(self.m, gid, unit)["invocation_id"]
        sample = MemberFixture()
        sample.store = self.db
        fact = sample.receipt_fact(author_task, iid, runtime_id=iid, model_id=self.m.model)
        self.spec = dict(member_id=author, project_id=pid, method="测试用入口比较", conditions="仅限测试",
                         counterexamples="对象不符", outcome="useful", evidence=fact["evidence"],
                         applies_to=["local.code.proposal", "proposal.decision"], model_scope=self.m.model)
        self.eid = self.db.propose_experience(**self.spec)["experience_id"]
        _publish(self.m.wb.gdir(gid)/"acceptance.json", dict(binding=dict(goal=gid, rehearsal=False),
                   pending=False, authorExperience={iid:self.eid}))
        self.req = dict(protocol="zhan.control-reuse.v1", action="confirm", goal=gid, unit=unit,
                        experience=self.eid, project=self.m.ref, target=self.db.experience_review_target(self.eid),
                        reviewer=case.reviewer.copy(), seat=team["review"], author=author,
                        grant=digest("test grant"), extra="仅供单元测试")
        self.sig = self.sign(self.req)
        self.allowed = True

    def sign(self, req):
        return self.key.sign(json.dumps(req, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())

    def run_action(self, action=apply):
        return action(self.m, self.req, self.sig, authorize=lambda: self.allowed)

    def counts(self):
        with closing(self.db._connect()) as db:
            return tuple(db.execute(query).fetchone()[0] for query in (
                "SELECT COUNT(*) FROM assignments WHERE authority_ref LIKE 'reuse.%'",
                "SELECT COUNT(*) FROM responsibility_facts WHERE event_type='review'",
                "SELECT COUNT(*) FROM experience_reviews"))

    def test_concurrent_calls_and_readback(self):
        self.assertRaises(Refusal, self.run_action, verify)
        self.assertEqual(self.counts(), (0, 0, 0))
        old = self.db.get_experience(self.eid)["confidence_bps"]
        with command(self.m.wb, self.goal), ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda _: self.run_action(), range(3)))
        fid = self.run_action(verify)
        self.assertEqual(results, [fid]*3)
        self.assertEqual(self.counts(), (1, 1, 1))
        fact = self.db.get_fact(fid)
        self.assertEqual(fact["member_id"], self.req["seat"]["holder"])
        self.assertNotEqual(fact["member_id"], self.req["reviewer"]["member"])
        self.assertRaises(KeyError, self.db.get_member, self.req["reviewer"]["member"])
        assignment = self.db.get_assignment(fact["assignment_id"])
        self.assertEqual((assignment["scope"], assignment["status"]), (["review"], "ended"))
        self.assertEqual(self.db.get_experience(self.eid)["confidence_bps"], old)
        self.assertEqual([e["sha256"] for e in fact["evidence"]],
                         [digest(self.req), sha256(self.sig).hexdigest(), digest(self.req["reviewer"])])
        self.assertTrue(_confirmed(self.db, self.goal, self.eid, self.spec))
        self.allowed = False
        self.assertRaises(Refusal, self.run_action, verify)

    def test_resume_after_each_commit(self):
        for name in ("assign_task", "record_review", "review_experience", "end_assignment"):
            current = getattr(self.db, name)

            def interrupted(*args, **kwargs):
                current(*args, **kwargs)
                raise OSError("simulated interruption after C commit")

            with mock.patch.object(self.db, name, side_effect=interrupted) as call:
                self.assertRaises(Refusal, self.run_action)
                call.assert_called_once()
            if name != "end_assignment":
                self.assertRaises(Refusal, self.run_action, verify)
        self.assertEqual(self.run_action(), self.run_action(verify))
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_invalid_or_foreign_requests_create_nothing(self):
        for patch in (dict(action="reject"), dict(project="other"), dict(unit="proposal-1-1"),
                      dict(seat=dict(self.req["seat"], term="old")), dict(author=self.req["seat"]["holder"]),
                      dict(reviewer=dict(self.req["reviewer"], member="other")), dict(grant="bad"),
                      dict(target=dict(self.req["target"], candidate_sha256="f"*64))):
            req = dict(self.req, **patch)
            self.assertRaises(Refusal, apply, self.m, req, self.sign(req), authorize=lambda: True)
        self.assertRaises(Refusal, apply, self.m, dict(self.req, extra="changed"), self.sig, authorize=lambda: True)
        self.assertRaises(Refusal, apply, self.m, self.req, self.sig[:-1], authorize=lambda: True)
        self.assertRaises(Refusal, apply, self.m, self.req, self.sig, authorize=lambda: 1)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_revocation_stops_next_step_and_other_grants_cannot_take_over(self):
        assign = self.db.assign_task

        def cancel(*args, **kwargs):
            task = assign(*args, **kwargs)
            self.allowed = False
            return task

        with mock.patch.object(self.db, "assign_task", side_effect=cancel):
            self.assertRaises(Refusal, self.run_action)
        self.assertEqual(self.counts(), (1, 0, 0))
        other = dict(self.req, grant="2"*64)
        self.assertRaises(Refusal, apply, self.m, other, self.sign(other), authorize=lambda: True)
        self.assertEqual(self.counts(), (1, 0, 0))
        self.allowed = True
        self.assertEqual(self.run_action(), self.run_action(verify))

    def test_damaged_evidence_cannot_be_repaired_by_replay(self):
        fid = self.run_action()
        with closing(self.db._connect()) as db:
            db.execute("UPDATE responsibility_facts SET evidence_json='[]' WHERE fact_id=?", (fid,))
        for action in (apply, verify):
            self.assertRaises(Refusal, self.run_action, action)
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_ended_office_term_no_longer_qualifies(self):
        from members.office import office, change_office
        mid = self.req["seat"]["holder"]
        change_office(self.db, mid, dict(action="release", version=office(self.db, mid)["version"],
                      requestId="release-reviewer"), authorize=self.m.check)
        self.assertRaises(Refusal, self.run_action)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_retraction_disables_readback_and_reapplication(self):
        self.run_action()
        holder = self.req["seat"]["holder"]
        pid = self.m.host.scope["project_id"]
        duty = self.db.assign_task(holder, pid, self.goal, scope=["review"], authority_ref="test-withdraw")
        ref = "independent-review://fixture/withdraw"
        fact = self.db.record_review(duty["assignment_id"], project_id=pid, goal_ref=self.goal, unit_ref=None,
                                     **self.req["target"], verdict="rejected", source_ref=ref,
                                     evidence=MemberFixture.evidence(ref))
        self.db.retract_experience(self.eid, holder, review_fact_id=fact["fact_id"], reason_ref="test-withdraw")
        for action in (apply, verify):
            self.assertRaises(Refusal, self.run_action, action)
        self.assertEqual(self.db.get_experience(self.eid)["status"], "retracted")
