"""Delivery-path regressions with short-lived test actors. No model or user decision."""
from copy import deepcopy
from unittest import TestCase, mock

from verification import project_review, review_addendum, review_addendum_session
from verification.delivery_packet import read_packet, trial_copy
from verification.review_sources import checksum, encode, parse
from . import test_addendum_qa as cases, test_review_meter_qa as meter
from .change_download import download
from .change_proof import check_trial_evidence
from .project_verification import verify


class Delivery(TestCase):
    def setUp(self):
        self.t=t=cases.AddendumQA()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.prepare()
        self.m=t.m
        self.f=t.f

    def test_delivery_proof_rebuild_and_changed_citations(self):
        f,m,t=self.f,self.m,self.t
        result=t.read(**t.auth)
        self.assertEqual(result["decision"],"pass")
        signed=parse(m.remote.with_suffix(".decision").read_bytes())["record"]
        proof=parse(m.remote.with_suffix(".evidence").read_bytes())
        for field in ("prior","exhibits","assignment","file","range","observation","methods"):
            with self.subTest(field=field):
                changed=deepcopy(proof)
                info=changed["modelReview"]["additional"]
                src=info["exhibits"]
                if field=="file":
                    src["files"]["view.css"]+="p {color:red}\n"
                elif field=="range":
                    src["citations"][0]="view.css:1-2"
                elif field=="observation":
                    src["observation"]+="追加内容"
                elif field=="methods":
                    changed["methods"].append("事后追加")
                else:
                    del info[field]
                payload=encode(changed)
                with self.assertRaises((*meter.REFUSED,KeyError)):
                    check_trial_evidence(m.trial,dict(signed,evidence=checksum(payload)),payload,f.reviewer.person)
        for ext in (".assigned",".nonconforming",review_addendum.ASSIGNED):
            with meter.altered(m.remote.with_suffix(ext),None):
                f.queue._step(f.goal)
                self.assertFalse((f.folder/"approved-plan.json").exists())
        f.queue._step(f.goal)
        self.assertTrue((f.folder/"approved-plan.json").exists())
        self.assertEqual(f.host.view(f.goal)["development"]["reviewUsage"],[result["usage"]])
        self.assertEqual(f.host.advance(f.goal)["status"],"awaiting_review")
        self.assertEqual(project_review.settle(*f.audit,m.remote.name,f.tested),(True,1))
        complete=f.host.advance(f.goal)
        self.assertEqual(complete["status"],"completed")
        self.assertEqual(verify(f.host,f.goal,refresh=True)["verdict"],"PASS")
        request=dict(capsuleSha256=complete["capsuleIntegrity"],trial=m.remote.name)
        packet=download(f.host,f.goal,request,proof=True)
        self.assertEqual(read_packet(packet,f.reviewer.person)["goal"],f.goal)
        target=f.base/"proven"
        trial_copy(packet,f.reviewer.person,f.source,target)
        for name in ("list.tsx","view.css"):
            self.assertEqual((target/name).read_bytes(),(f.tested/name).read_bytes())
        self.assertFalse((f.folder/"acceptance.json").exists())
        t.once()

    def test_interruption_after_assignment_or_with_only_one_saved_copy_does_not_retry(self):
        f,t,m=self.f,self.t,self.m
        original=review_addendum_session.publish_once
        def interrupt(path,payload):
            if path.name==m.remote.name+review_addendum.ASSIGNED:
                raise InterruptedError
            original(path,payload)
        with mock.patch.object(review_addendum_session,"publish_once",side_effect=interrupt):
            self.assertRaises(InterruptedError,t.read,**t.auth)
        local,remote=m.paths(review_addendum.ASSIGNED)
        self.assertTrue(local.exists())
        self.assertFalse(remote.exists())
        f.close()
        f.open()
        t.blocked()
        t.blocked(limit=0)
        t.generate.assert_not_called()
        m.no_release()

    def test_revocation_at_generation_cannot_sign_or_publish(self):
        f,t,m=self.f,self.t,self.m
        def interrupted(*args,**kwargs):
            outcome=cases.receipt(*args,**kwargs)
            (f.reviewer.home/"STOP").touch()
            return outcome
        t.generate.side_effect=interrupted
        t.blocked()
        (f.reviewer.home/"STOP").unlink()
        t.blocked()
        t.blocked(limit=0)
        t.once()
        m.no_release()

    def test_incomplete_new_review_never_hides_a_missing_original_as_processing(self):
        f,t,m=self.f,self.t,self.m
        t.generate.side_effect=RuntimeError("isolated test interruption")
        self.assertRaises(RuntimeError,t.read,**t.auth)
        with meter.altered(m.remote.with_suffix(".nonconforming"),None):
            f.queue._step(f.goal)
            view=f.host.view(f.goal)
            self.assertEqual(view["statusLabel"],"独审材料需核对")
            self.assertNotIn("reviewUsage",view["development"])
        t.once()
        m.no_release()
