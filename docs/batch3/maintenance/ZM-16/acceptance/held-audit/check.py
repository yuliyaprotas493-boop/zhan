"""Disposable loopback, existing fixture keys and inference stubs only."""
import unittest
from unittest.mock import patch,Mock
from base64 import b64decode,b64encode
from stage_e import test_pending_progress as pending, engineering, work_order, work_site
from stage_e import test_review_meter_qa as meter
from verification import project_review as reviews, engineering_judgement as audit
from verification.review_sources import checksum
from verification.test_engineering_judgement import receipt

class Personal(unittest.TestCase):
    def setUp(self):
        t=self.t=pending.WorkProgress()
        self.addCleanup(t.doCleanups)
        create=engineering.create
        def family(home,role,name,family):
            return create(home,role,name,work_order.LOCAL_REVIEW if role=='reviewer' else 'gpt')
        with patch.object(engineering,'create',family):
            t.setUp()
        self.gen=Mock(side_effect=AssertionError("unexpected inference"))
        for name in ('generate','generate_review'):
            self.enterContext(patch.object(audit.local,name,self.gen))
        self.enterContext(patch.object(audit.assets,'verify',return_value={'fingerprint':audit.assets.FINGERPRINT}))
        raw=b"button {display:block}"
        t.t.w.form["files"].append(dict(path="src/view.css",size=len(raw),sha256=checksum(raw)))
        t.t.w.contents.append(b64encode(raw).decode())
        t.first()
        t.publish()
        t.trial()
        reviewer=engineering.Operator(t.home/'reviewer','reviewer')
        original=t.home/'copy'
        work_site.write_copy(original,{'src/title.ts':b64decode(t.t.w.contents[0]),'src/view.css':raw})
        tested=t.home/'tested'
        actor=(t.data,t.gid,reviewer)
        ref,_=reviews.inspect(*actor,original,tested)
        self.remote=t.data/'work/private/trial-requests'/ref
        self.engine=t.home/'engine'
        self.engine.mkdir()
        checks=t.home/'criteria.txt'
        checks.write_text('判据\n名册标题。\n实测\n对照旧版与本版。')
        log=t.home/'read.txt'
        log.write_text((tested/'src/title.ts').read_text())
        self.args=(*actor,ref,tested,['读取标题文件'],[log],checks)
        self.claim=reviewer.home/('engineering-'+audit.prepare(self.remote.with_suffix('.json').read_bytes(),checks.read_text(),whole=True)['order'])
        self.original=t.t.call(pending.qa.FOLLOW)
        self.assertEqual(self.original['blocked'],0)
        item,=self.original['items']
        self.assertEqual((item['id'],item['topicId'],item['phase']),(t.key,t.note['id'],'recorded'))
        self.step('review')

    def step(self,label):
        t=self.t
        before=t.t.snapshot(t.key)
        calls=self.gen.call_count
        with patch.object(engineering.Operator,'authorize',side_effect=AssertionError("unexpected signature")):
            for i in range(2):
                row=t.t.call(pending.PROGRESS)
                if label is None:
                    self.assertEqual(row,dict(items=[],blocked=1))
                else:
                    item,=row['items']
                    self.assertEqual(item.pop('progress'),dict(round=1,step=label))
                    self.assertEqual(row,self.original)
        self.assertEqual(t.t.snapshot(t.key),before)
        self.assertEqual(calls,self.gen.call_count)
        for name in ('meta','acceptance','approved-plan','order-2','decision-1'):
            self.assertFalse((t.stage/(name+'.json')).exists())
        self.assertFalse(self.remote.with_suffix('.decision').exists())

    def test_addendum(self):
        self.gen.side_effect=lambda *a,**k:dict(receipt(*a,**k),raw=meter.answer())
        with self.assertRaisesRegex(ValueError,'缺少明确审阅结果'):
            reviews.adjudicate(*self.args,engine=self.engine,limit=1)
        self.step('reviewClaimed')
        prior=reviews.account_review(*self.args,engine=self.engine,receipt_sha256=checksum((self.claim/'1.json').read_bytes()))
        self.assertEqual(prior['usage']['calls'],1)
        self.step('reviewHeld')
        obs=self.t.home/'additional.txt'
        obs.write_text('另行核对名册显示的标题和用户交办的原话。')
        opts=dict(citations=['src/view.css:1-1'],observation=obs)
        plan=reviews.addendum(*self.args,**opts)
        self.gen.side_effect=lambda *a,**k:dict(receipt(*a,**k),raw=meter.answer(basis='需要更多信息'))
        row=reviews.addendum(*self.args,**opts,engine=self.engine,grant=plan['grant'],limit=1,token_limit=plan['maxTotal'])
        self.assertEqual((row['decision'],row['usage']['calls'],row['usage']['total']),('unknown',2,1000))
        self.step('reviewHeld')
        for suffix,bad,label in [('.held-addendum',None,'reviewClaimed'),('.held-addendum',b'{}',None),('.assigned-addendum',None,None),('.nonconforming',None,None),('.assigned',None,None)]:
            with meter.altered(self.remote.with_suffix(suffix),bad):
                self.step(label)
        for name in ('DEVELOPMENT_REVOKED','GOVERNANCE_REVOKED'):
            with meter.altered(self.t.data/'work'/name,b''):
                self.step(None)
        self.step('reviewHeld')
        self.assertEqual(self.gen.call_count,2)

    def test_stopped(self):
        self.gen.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            reviews.adjudicate(*self.args,engine=self.engine,limit=1)
        self.step('reviewClaimed')
        row=reviews.report_unresolved(*self.args,engine=self.engine,confirm_stopped=True,
            plan_sha256=checksum((self.claim/'plan.json').read_bytes()),assignment_sha256=checksum(self.remote.with_suffix('.assigned').read_bytes()))
        self.assertEqual(row['decision'],'unknown')
        self.assertNotIn('usage',row)
        self.step('reviewUnresolved')
        with meter.altered(self.remote.with_suffix('.unresolved'),b'{}'):
            self.step(None)
        self.step('reviewUnresolved')
        self.assertEqual(self.gen.call_count,1)

    def test_valid_unknown(self):
        self.gen.side_effect=lambda *a,**k:dict(receipt(*a,**k),raw=meter.answer(basis='需要更多信息'))
        row=reviews.adjudicate(*self.args,engine=self.engine,limit=1)
        self.assertEqual((row['decision'],row['usage']['calls']),('unknown',1))
        self.step('reviewHeld')
        with meter.altered(self.remote.with_suffix('.context'),b'{}'):
            self.step(None)
        self.step('reviewHeld')
        self.assertEqual(self.gen.call_count,1)

if __name__=='__main__': unittest.main(verbosity=2)
