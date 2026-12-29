"""ZM-15 offline independent contract test. Official fixture roles only, no sockets."""
from pathlib import Path
import os, json, tempfile, sys, shutil, sqlite3, inspect
from types import SimpleNamespace as NS
from contextlib import closing
from unittest import TestCase, main, mock
from threading import Event
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from hashlib import sha256
from stage_e import (test_project_shelf as shelf_test,project_shelf as shelf,
    test_engineering_acceptance as engineering_test,engineering,
    personal_intake,personal_space,development_intake as ledger,
    project_commission as pc, workspace_switch as ws,project_follow_up)
from stage_e.continuity.trial import ProjectSeal
from stage_e.project_routes import dispatch
from stage_e.local_project import _publish
from stage_e.routes import PREFIX
from batch2_protocol import Refusal
from members.office import change_office, office
from members.studio import team
KIT=Path(os.environ['ZHAN_QA_PACKAGE']).resolve(strict=True)
ROOT=Path(__file__).resolve().parent
assert Path(tempfile.gettempdir()).is_relative_to(ROOT)
TARGET=os.environ.get('REVISION','bb5181157d444ccae04998b7a7c2a27175d3b43c')
NEW="  本次原话 • 请保留中文，新增姓名检索。\r\n第二行\t🛠  "
PREV='旧稿不得传送紫罗兰'
PRIVATE='另一条私人草稿勿传'
DISC='讨论不可传送紫薇花'
DENIAL=(Refusal,ValueError,KeyError)
def emit(event,**kwargs):
    print(json.dumps(dict(event=event,liveDispatch=False,**kwargs),ensure_ascii=False,sort_keys=True),flush=True)

def relocated(*args,**kw):
    if kw.get('dir')=='/tmp':
        kw['dir']=os.environ['TMPDIR']
    return tempfile.TemporaryDirectory(*args,**kw)

class Contract(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base_seal=ProjectSeal(KIT,(KIT/'manifest.json').read_bytes())
        assert cls.base_seal.revision==TARGET
        # Check all changed backend files against the installed package.
        for file in ['stage_e/project_commission.py','stage_e/project_shelf.py',
                 'stage_e/personal_intake.py','stage_e/workspace_switch.py','orca/stage_e_mount.py']:
            path=Path(pc.__file__).parents[1]/file
            assert (KIT/'backend'/file).read_bytes()==path.read_bytes(),file
        emit('kit',revision=TARGET,seal=cls.base_seal.digest,productionMatches=5)
    def setUp(self):
        self.enterContext(mock.patch.object(shelf,'TemporaryDirectory',relocated))
        self.enterContext(mock.patch('socket.socket.connect',side_effect=AssertionError('Network forbidden')))
        self.enterContext(mock.patch('socket.socket.bind',side_effect=AssertionError('Network forbidden')))
        self.s=s=shelf_test.ProjectShelf()
        self.addCleanup(s.doCleanups)
        s.setUp()
        assert s.home.is_relative_to(ROOT)
        self.seal=self.base_seal
        if 'seal' in self._testMethodName:
            local=shutil.copytree(KIT,s.home/'package')
            self.seal=ProjectSeal(local,(local/'manifest.json').read_bytes())
        self.f=f=engineering_test.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.home=s.home
        f.author=engineering.Operator(s.home/'engineer','engineer')
        f.reviewer=engineering.Operator(s.home/'reviewer','reviewer')
        s.form.update(orders=2,title='一次性交办甲')
        self.serial=count()
        self.restart()
        self.note=self.idea(PREV)
        self.note=self.change(self.note,'revise',text=NEW)
        self.note=self.change(self.note,'option',option=DISC)
        self.idea(PRIVATE)
        self.assertEqual(self.note['text'],NEW)
        self.body=self.base()
    def restart(self):
        self.owner=personal_space.open_space(self.s.profile)
        self.owner.workbench.trial=self.seal
        self.app=ws.Desktop(self.s.profile)
        self.app.check_owner()
        self.desk=ws._Workspace(self.app,NS(stage_e_project_host=self.owner),self.owner,None)
        self.assertTrue(self.desk.authorize())
        self.s.shelf=self.desk.shelf
    def base(self):
        return dict(session=self.desk.session,topicId=self.note['id'],revision=self.note['revision'])
    def idea(self,text,**kw):
        return self.personal('/deliberations',dict(requestId=f'q-{next(self.serial)}',text=text,**kw))
    def change(self,item,kind,**kw):
        return self.personal('/deliberations/'+item['id']+'/events',dict(kind=kind,expectedRevision=item['revision'],requestId=f'q-{next(self.serial)}',**kw))
    def personal(self,path,data):
        status,reply,mime=dispatch(self.owner,PREFIX+path,data)
        self.assertEqual(status,200,reply)
        return reply
    def action(self,op,**kw):
        body=dict(self.body,**kw)
        if op in ('open','create'):
            return self.desk._prepare(pc.ENGINEERING+op,body)
        return pc.prepare(self.desk,pc.ENGINEERING+op,body)
    def new(self):
        view=self.action('prepare',form=self.s.form)
        self.assertEqual(view['text'],NEW)
        self.assertTrue(view['creating'])
        self.assertFalse(self.s.shelf.root.exists())
        approved=dict(form=self.s.form,preview=view['project']['preview'],contents=self.s.contents)
        self.shift=self.action('create',**approved)
        self.key=self.shift.plan['id']
        self.f.data=self.shift.data
        self.f.work=self.f.data/'work'
        self.assertFalse(self.f.work.exists())
        return approved
    def mount(self,approval=True):
        app=self.app
        app.pending=self.shift
        app.recheck_target(self.f.data,self.owner)
        f=self.f
        self.host=h=f.open_host(f.work)
        h.workbench.trial=self.seal
        _publish(f.work/'.owner','test'*10)
        app.mark_started()
        personal_intake.attach(h,self.owner)
        self.current=ws._Workspace(app,NS(stage_e_project_host=h),h,self.shift)
        self.assertTrue(self.current.authorize())
        self.assertEqual(self.current.continuations.booked,self.key)
    def reopen(self):
        view=self.s.shelf.inspect(self.key)
        self.shift=self.desk._prepare('reopen',dict(id=self.key,preview=view['preview']))
        self.mount()
    def existing(self):
        view=self.action('preview',id=self.key)
        self.assertFalse(view['creating'])
        self.shift=self.action('open',id=self.key,preview=view['project']['preview'])
        return view
    def submit(self):
        return pc.submit(self.current,self.shift)
    def snapshot(self):
        with closing(ledger._db(self.host.changes,read_only=True)) as db:
            rows={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('requests','development_orders','development_pending','development_retries')}
            rows['remaining']=ledger.remaining(self.host.changes,db)
            rows['goals']=[g for g, in db.execute('SELECT goal FROM development_orders')]
        return rows
    def wait_and_modify(self,operation):
        # Real lock conflict. Trace observes SQL only. No fabricated ledger rows.
        start=Event()
        connect=ledger._db
        def trace(*args,**kw):
            db=connect(*args,**kw)
            db.set_trace_callback(lambda sql: start.set() if sql=='BEGIN IMMEDIATE' else None)
            return db
        with ThreadPoolExecutor(1) as pool,closing(connect(self.host.changes)) as holder:
            holder.execute('BEGIN IMMEDIATE')
            with mock.patch.object(ledger,'_db',side_effect=trace):
                pending=pool.submit(self.submit)
                self.assertTrue(start.wait(40))
                self.assertFalse(pending.done())
                operation()
                holder.rollback()
                try:
                    gid=pending.result(timeout=30)
                except DENIAL as exc:
                    return type(exc).__name__+':'+str(exc)
                return gid
    def test_seal_wait(self):
        self.new()
        self.mount()
        def mutate():
            self.assertTrue(self.seal.intact())
            # Simulate replacing a packaged asset during the wait without modifying code.
            p=self.seal.root/'README.md'
            p.write_bytes(p.read_bytes()+b'\n')
            self.assertFalse(self.seal.intact())
        result=self.wait_and_modify(mutate)
        snap=self.snapshot()
        emit('package_change_during_sqlite_wait',sealIntact=self.seal.intact(),outcome=result,**snap)
        self.assertEqual(snap['development_orders'],0)
    def test_revoke_while_wait(self):
        self.new()
        self.mount()
        for directory,marker in [(self.f.work,'DEVELOPMENT_REVOKED'),(self.f.work,'GOVERNANCE_REVOKED'),(self.s.profile/'desk','DELIBERATIONS_REVOKED')]:
            p=directory/marker
            outcome=self.wait_and_modify(p.touch)
            p.unlink()
            snap=self.snapshot()
            emit('grant_withdrawn_during_sqlite_wait',marker=marker,outcome=outcome,**snap)
            self.assertEqual(snap['development_orders'],0)
if __name__=='__main__':
    main(verbosity=2)
