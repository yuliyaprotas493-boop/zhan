from edges import Edges
from intake import *
from intake import _publish
from batch2_protocol import digest
from stage_e import text_scope, text_programs, text_service
from base64 import b64encode

class Older(Edges):
    def test_local_order_still_usable(self):
        root=text_programs.location(self.s.profile)
        root.mkdir(mode=0o700)
        pair={r:engineering.create(root/r,r,*text_scope.PROGRAMS[r],service=True) for r in ('engineer','reviewer')}
        record=text_programs._record(self.app.owner,pair)
        _publish(root/'binding.json',record)
        _publish(self.s.profile/text_programs.PIN,digest(record))
        self.desk.shelf.programs=text_programs.binding(self.s.profile,self.app.owner)
        raw='这是资料。\n'.encode()
        text='把「资料」改成「名册」'
        self.note=self.idea(text)
        self.body=self.base()
        form=dict(self.s.form,**pair,files=[dict(path='说明.md',size=len(raw),sha256=sha256(raw).hexdigest())])
        view=self.s.shelf.preview(form)
        self.shift=self.desk._prepare('create',dict(form=form,preview=view['preview'],contents=[b64encode(raw).decode()]))
        self.assertIsNone(self.shift.commission)
        self.key=self.shift.plan['id']
        f=self.f
        f.data=self.shift.data
        f.work=f.data/'work'
        f.author=engineering.Operator(root/'engineer','engineer',service=True)
        f.reviewer=engineering.Operator(root/'reviewer','reviewer',service=True)
        self.mount()
        self.assertEqual(self.snapshot()['remaining'],2)
        self.host.close()
        self.restart()
        self.body=self.base()
        local=pc.prepare(self.desk,'commissions/projects',self.body)
        self.assertEqual([r['id'] for r in local['items']],[self.key])
        self.assertEqual(self.action('projects')['items'],[])
        with self.assertRaises(DENIAL):
            self.action('preview',id=self.key)
        view=pc.prepare(self.desk,'commissions/preview',dict(self.body,id=self.key))
        self.assertIn('textPlan',view)
        self.shift=self.desk._prepare('commissions/open',dict(self.body,id=self.key,preview=view['project']['preview']))
        self.mount()
        service=text_service.Service(self.current,self.shift,publish=lambda event:None)
        self.addCleanup(service.engine.close)
        self.host.workbench.text_service=service
        self.assertTrue(service.available(self.host.changes))
        gid=self.submit()
        self.assertEqual(self.host.changes.mandate(gid)['body']['text'],text)
        self.assertEqual(self.snapshot()['remaining'],1)
        emit('ordinary_creation_and_legacy_text_order',registered=True,localOnly=True,approved=True,workerStarted=False,**self.snapshot())
    def test_existing_reappointment_old_preview(self):
        self.new()
        self.mount()
        self.assertEqual(self.snapshot()['remaining'],2)
        self.restart()
        self.body=self.base()
        before=self.action('preview',id=self.key)
        self.reappoint()
        after=self.action('preview',id=self.key)
        self.assertNotEqual(before['project']['preview'],after['project']['preview'])
        with self.assertRaises(DENIAL):
            self.action('open',id=self.key,preview=before['project']['preview'])
        self.assertEqual(self.snapshot()['requests'],0)
        self.shift=self.action('open',id=self.key,preview=after['project']['preview'])
        self.host.close()
        self.mount()
        gid=self.submit()
        self.assertEqual(self.host.changes.mandate(gid)['team'],team(self.host.changes.registry,include_terms=True))
        emit('reappointed_fresh_preview',oldTokenRejected=True,newTermMatched=True,**self.snapshot())
    def test_rewrite_after_approval_before_switch(self):
        self.new()
        self.note=self.change(self.note,'revise',text='新原话不在上次确认范围内')
        self.mount()
        with self.assertRaises(DENIAL):
            self.submit()
        self.assertEqual(self.snapshot()['requests'],0)
        emit('note_changed_after_approval',**self.snapshot())
