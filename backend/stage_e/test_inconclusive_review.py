"""Protocol tests only. Disposable actors and stub counts, no engine or real project signatures."""
from unittest import TestCase,mock

from batch2_protocol import Refusal
from verification import project_review as reviews, engineering_judgement as audit
from verification.review_sources import checksum,encode,parse
from verification.test_engineering_judgement import receipt
from . import test_work_order,work_order,engineering
from .development_queue import _changed
from .change_proof import check_trial_evidence


class Inconclusive(TestCase):
    def setUp(self):
        f=self.case=test_work_order.Issued()
        self.addCleanup(f.doCleanups)
        f.initialize({"engineer":"gpt","reviewer":work_order.LOCAL_REVIEW})
        def revision():
            text="".join(f"export const item{n} = '原件标记';\n" for n in range(131))
            (f.revision/"list.tsx").write_text(text)
            return engineering.submit(f.data,f.goal,f.engineer,f.ticket,f.revision,f.notes)
        f.hand_back=revision
        self.ref=f.pending()
        self.review=f.reviewer.home/self.ref
        checks=f.base/"criteria.txt"
        checks.write_text("判据\n一次性流程夹具，读取多行。\n实测\n对照三处行号。")
        self.args=(*f.audit,self.ref,f.tested,["读取夹具"],[f.log],checks)
        self.engine=f.base/"engine"
        self.engine.mkdir()
        self.inbox=f.work/"private/trial-requests"
        self.files=lambda suffix:self.inbox/(self.ref+suffix)
        self.raw=self.files(".json").read_bytes()
        self.claim=f.reviewer.home/("engineering-"+audit.prepare(self.raw,checks.read_text())["order"])
        self.enterContext(mock.patch.object(audit.assets,"verify",return_value={"fingerprint":audit.assets.FINGERPRINT}))
        def insufficient(*args,**kwargs):
            event=receipt(*args,**kwargs)
            event["raw"]=encode(dict(decision="无法判断",basis="测试片段缺少其他上下文",counterexample="需要联合核对多行")).decode()
            return event
        self.short=self.enterContext(mock.patch.object(audit.local,"generate",side_effect=insufficient))
        self.whole=self.enterContext(mock.patch.object(audit.local,"generate_review",side_effect=receipt))

    def segmented(self):
        with mock.patch.object(audit,"plan_for",side_effect=lambda home,raw,checks:audit.prepare(raw,checks)):
            result=reviews.adjudicate(*self.args,engine=self.engine,limit=8)
        self.assertEqual(result["decision"],"unknown")
        self.assertGreater(result["calls"],1)
        self.assertEqual(self.short.call_count,result["calls"])
        self.assertEqual(self.whole.call_count,0)
        self.assertTrue(self.files(".context").is_file())
        self.assertFalse(self.files(".decision").exists())
        return result

    def joint(self,**kwargs):
        return reviews.adjudicate(*self.args,joint=True,engine=self.engine,**kwargs)

    def test_replay_only_without_journal_claims_nothing(self):
        self.assertRaises(ValueError,reviews.adjudicate,*self.args,engine=self.engine,limit=0)
        self.assertFalse((self.review/"review-input.json").exists())
        self.assertFalse(self.claim.exists())
        self.assertFalse((self.review/"review-input.json").exists())
        self.assertRaises(ValueError,self.joint,limit=1,token_limit=16384)
        self.assertFalse(self.files(".context").exists())
        self.assertFalse(self.files(".decision").exists())
        self.short.assert_not_called()
        self.whole.assert_not_called()

    def test_aborted_generation_gets_no_charge_or_automatic_retry(self):
        f=self.case
        self.whole.side_effect=RuntimeError("test-only interruption")
        opts=dict(engine=self.engine,limit=1,token_limit=16384)
        self.assertRaises(RuntimeError,reviews.adjudicate,*self.args,**opts)
        self.assertTrue(_changed(f.queue.waiting[f.goal]))
        f.queue._step(f.goal)
        view=f.host.view(f.goal)
        self.assertEqual(view["statusLabel"],"等待独审回执")
        self.assertNotIn("reviewUsage",view["development"])
        self.assertNotIn("roundReviews",view["development"])
        self.assertTrue(self.files(".assigned").is_file())
        self.assertFalse(self.files(".context").exists())
        self.assertFalse(self.files(".decision").exists())
        self.assertRaises(ValueError,reviews.adjudicate,*self.args,**opts)
        self.assertRaises(ValueError,self.joint,**{k:v for k,v in opts.items() if k!="engine"})
        self.assertFalse((f.folder/"meta.json").exists())
        self.whole.assert_called_once()

    def test_held_review_never_authorizes_work_and_joint_binds_prior(self):
        from .work_site import Site
        f=self.case
        original=self.segmented()
        self.assertTrue(_changed(f.queue.waiting[f.goal]))
        f.queue._step(f.goal)
        self.assertFalse(_changed(f.queue.waiting[f.goal]))
        view=f.host.view(f.goal)
        self.assertEqual(view["statusLabel"],"独审证据不足")
        self.assertEqual(view["development"]["reviewUsage"],[original["usage"]])
        self.assertEqual(Site(f.data,f.goal).pending_progress(),dict(round=1,step="reviewHeld"))
        self.assertNotIn("roundReviews",view["development"])
        self.assertFalse((f.folder/"meta.json").exists())
        self.assertEqual(reviews.adjudicate(*self.args,engine=self.engine,limit=0),original)
        plan=reviews.adjudicate(*self.args,joint=True)
        self.assertEqual(plan["calls"],1)
        self.assertEqual(plan["priorUsage"],original["usage"])
        for cap in ({},{"token_limit":plan["maxTotal"]-1}):
            self.assertRaises(ValueError,self.joint,limit=1,**cap)
        self.assertRaises(ValueError,self.joint,limit=2,token_limit=plan["maxTotal"])
        log=f.log.read_bytes()
        f.log.write_text("其他日志")
        self.assertRaises(ValueError,self.joint,limit=1,token_limit=plan["maxTotal"])
        f.log.write_bytes(log)
        old=(self.claim/"complete").read_bytes()
        (self.claim/"complete").write_bytes(b"null")
        self.assertRaises(ValueError,self.joint,limit=1,token_limit=plan["maxTotal"])
        (self.claim/"complete").write_bytes(old)
        self.whole.assert_not_called()
        result=self.joint(limit=1,token_limit=plan["maxTotal"])
        self.assertEqual(result["decision"],"pass")
        self.assertEqual(self.joint(limit=0),result)
        self.whole.assert_called_once()
        self.assertEqual(self.short.call_count,original["calls"])
        proof=parse(self.files(".evidence").read_bytes())
        decision=parse(self.files(".decision").read_bytes())["record"]
        self.assertEqual(proof["modelReview"]["prior"],parse(self.files(".context").read_bytes()))
        proof["modelReview"]["prior"]["record"]["report"]["calls"]=1
        wrong=encode(proof)
        self.assertRaises(ValueError,check_trial_evidence,self.raw,dict(decision,evidence=checksum(wrong)),wrong,f.reviewer.person)
        f.queue._step(f.goal)
        self.assertTrue((f.folder/"meta.json").exists())
        final=f.host.view(f.goal)["development"]
        self.assertEqual(final["roundReviews"][0]["decision"],"pass")
        usage,=final["reviewUsage"]
        self.assertEqual(usage["calls"],original["calls"]+1)
        self.assertEqual(usage["total"],(original["calls"]+1)*500)
        self.assertTrue(usage["supplemental"])

    def test_second_inconclusive_claim_is_final_and_tamper_fails_closed(self):
        f=self.case
        first=self.segmented()
        self.whole.side_effect=self.short.side_effect
        result=self.joint(limit=1,token_limit=16384)
        self.assertEqual(result["status"],"insufficient")
        self.assertEqual(self.joint(limit=0),result)
        self.whole.assert_called_once()
        f.queue._step(f.goal)
        self.assertFalse(self.files(".decision").exists())
        self.assertFalse((f.folder/"meta.json").exists())
        projection=f.host.view(f.goal)["development"]
        self.assertEqual(projection["reviewUsage"][0]["calls"],first["calls"]+1)
        self.assertFalse(projection["insufficientReview"]["contextReview"])
        self.files(".context").write_text("{}")
        view=f.host.view(f.goal)
        self.assertNotIn("reviewUsage",view["development"])
        self.assertRaises(ValueError,self.joint,limit=1,token_limit=16384)
        self.whole.assert_called_once()
