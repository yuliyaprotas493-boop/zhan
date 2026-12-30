"""Read-only reuse details. Reuse the verdict suite's isolated, fictional signed fixture."""
from contextlib import closing
from hashlib import sha256
import json
from unittest import TestCase, mock

from batch2_protocol import Refusal, digest
from . import reuse_grant as grant, test_experience_verdict, test_reuse_grant


class PermissionEvidence(TestCase):
    def setUp(self):
        self.case = test_reuse_grant.ReuseGrantTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def detail(self, expected):
        code, view, _ = grant_routes = test_reuse_grant.routes.get(self.case.case.manager.wb,self.case.path)
        self.assertEqual(code,200)
        revision = self.case.state(expected,grant_routes)
        info = view["projectDelivery"]["learningEvidence"]
        self.assertEqual((info["goalId"],info["capsuleSha256"],info["revision"]),
                         (self.case.goal,self.case.capsule,revision))
        return info

    def test_no_attribution_to_signer_or_material_disclosure(self):
        info = self.detail("available")
        manager = self.case.case.manager
        team = manager.mandate(self.case.goal)["team"]
        seat = team["review"]
        reviewer = manager.host.trusted_reviewer
        self.assertEqual(info,dict(version=1, goalId=self.case.goal, capsuleSha256=self.case.capsule,
            revision=self.case.state("available"), verdict="unasked", custodian=team["decision"]["name"],
            reviewer=seat["name"],termStartMs=seat["startedMs"],signer="project",
            keyTag=sha256(bytes.fromhex(reviewer["public_key"])).hexdigest()[:12],
            candidateTag=digest("candidate-"+self.case.goal)[:12],receiptTag=digest("receipt")[:12]))
        for item in (self.case.case.body["text"], reviewer["public_key"], reviewer["instance"],
                     seat["term"],seat["holder"],manager.ref):
            self.assertNotIn(item,json.dumps(info,ensure_ascii=False))
        self.assertFalse(self.case.folder.exists())
        self.case.verify.assert_not_called()
        self.case.apply.assert_not_called()

    def test_late_incomplete_and_conflicting_materials_are_never_confirmations(self):
        path = self.case.allow()
        info = self.detail("waiting")
        self.assertEqual((info["verdict"],info["requestTag"]),("waiting",path.stem[:12]))
        path.with_suffix(".sig").write_bytes(b"partial")
        self.assertEqual(self.detail("waiting")["verdict"],"unverified")
        path.with_suffix(".reject").write_bytes(test_reuse_grant.TOKEN)
        self.assertEqual(self.detail("waiting")["verdict"],"unverified")
        self.case.state("disabled",self.case.post(self.case.body("stop",info["revision"])))
        disabled = self.detail("disabled")
        self.assertEqual(disabled["verdict"],"unverified")
        self.assertNotIn("confirmedMs",disabled)
        self.case.verify.assert_not_called()
        self.case.apply.assert_not_called()

    def test_permission_change_during_detail_read_suppresses_stale_result(self):
        self.case.allow()
        manager = self.case.case.manager
        head = grant._head(manager,self.case.goal)
        state = {}
        with mock.patch.object(grant,"_head",side_effect=[head,(*head[:3],0)]):
            grant.describe(manager,self.case.goal,{},state)
        self.assertEqual(state,{})
        self.case.apply.assert_not_called()


class StoppedHistory(TestCase):
    def setUp(self):
        # No new signing operation. The signed control request belongs to VerdictTests' disposable database.
        case = self.case = test_experience_verdict.VerdictTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        raw = grant.serialized(case.req)
        self.identifier = sha256(raw).hexdigest()
        self.revision = digest("stopped")
        folder = grant._folder(case.m)
        folder.mkdir(mode=0o700,exist_ok=True)
        self.path = folder/(self.identifier+".json")
        self.path.write_bytes(raw)
        self.path.with_suffix(".sig").write_bytes(case.sig)
        self.head = self.enterContext(mock.patch.object(grant,"_head",return_value=(
            self.revision,self.identifier,case.req["grant"],0)))

    def history(self):
        with mock.patch.object(grant.experience_verdict,"apply",side_effect=AssertionError("read attempted write")):
            return grant._stopped_confirmation(self.case.m,self.case.req,self.revision,self.identifier)

    def test_signature_alone_cannot_fill_member_record(self):
        self.assertRaises(ValueError,self.history)
        self.assertEqual(self.case.counts(),(0,0,0))

    def test_verified_record_stays_readable_but_does_not_become_authority(self):
        self.case.run_action()
        with closing(self.case.db._connect()) as db:
            at, = db.execute("SELECT at FROM experience_reviews").fetchone()
        self.assertEqual(self.history(),int(at*1000))
        self.assertFalse(grant._authorized(self.case.m,self.case.req,self.revision,self.identifier))
        self.assertEqual(self.case.counts(),(1,1,1))
        # Neither a re-allow nor a new stop revives this read's old permission snapshot.
        self.head.return_value = (self.revision,self.identifier,self.case.req["grant"],1)
        self.assertRaises(Refusal,self.history)
        self.head.return_value = (digest("another stop"),self.identifier,self.case.req["grant"],0)
        self.assertRaises(Refusal,self.history)

    def test_changed_decision_or_receipt_is_not_an_audit_record(self):
        fid = self.case.run_action()
        self.path.with_suffix(".reject").write_bytes(b"conflict")
        self.assertRaises(Refusal,self.history)
        self.path.with_suffix(".reject").unlink()
        self.path.with_suffix(".sig").write_bytes(b"x"*64)
        self.assertRaises(Refusal,self.history)
        self.path.with_suffix(".sig").write_bytes(self.case.sig)
        with closing(self.case.db._connect()) as db:
            db.execute("UPDATE responsibility_facts SET evidence_json='[]' WHERE fact_id=?",(fid,))
        self.assertRaises(Refusal,self.history)
        self.assertEqual(self.case.counts(),(1,1,1))

    def test_stopped_history_does_not_survive_office_release(self):
        from members.office import office, change_office
        self.case.run_action()
        holder = self.case.req["seat"]["holder"]
        change_office(self.case.db,holder,dict(action="release",version=office(self.case.db,holder)["version"],
                      requestId="release-reviewer"),authorize=self.case.m.check)
        self.assertRaises(Refusal,self.history)
        self.assertEqual(self.case.counts(),(1,1,1))
