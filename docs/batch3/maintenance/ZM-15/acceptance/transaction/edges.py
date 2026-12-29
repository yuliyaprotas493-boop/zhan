from expanded import Expanded
from intake import *
from intake import _publish
from batch2_protocol import digest
from stage_e import text_scope, text_programs
from threading import Barrier
from base64 import b64encode

class Edges(Expanded):
    def test_real_competing_quota(self):
        self.prepared_existing()
        staged=Event()
        release=Event()
        entered=Event()
        register=ledger._register
        db_open=ledger._db
        def hold(mgr,db,body,*args,**kw):
            ref=register(mgr,db,body,*args,**kw)
            if body['requestId']=='confirmed-other':
                self.assertTrue(db.in_transaction)
                staged.set()
                self.assertTrue(release.wait(60))
            return ref
        def observe(*args,**kw):
            db=db_open(*args,**kw)
            def trace(sql):
                if staged.is_set() and sql=='BEGIN IMMEDIATE':
                    entered.set()
            db.set_trace_callback(trace)
            return db
        with mock.patch.object(ledger,'_register',side_effect=hold),mock.patch.object(ledger,'_db',side_effect=observe),ThreadPoolExecutor(2) as pool:
            other=pool.submit(self.host.submit_text,'独立且已确认的普通工程请求',request_id='confirmed-other')
            try:
                self.assertTrue(staged.wait(40))
                receipt=pool.submit(self.submit)
                self.assertTrue(entered.wait(40))
                self.assertFalse(receipt.done())
            finally:
                release.set()
            gid=other.result(timeout=30)['id']
            try:
                outcome=receipt.result(timeout=30)
            except DENIAL as exc:
                outcome=type(exc).__name__+':'+str(exc)
        snap=self.snapshot()
        emit('competing_quota',acceptedGoal=gid,outcome=outcome,**snap)
        self.assertEqual(snap['goals'],[gid])
        self.assertEqual(snap['requests'],1)
        self.assertEqual(snap['remaining'],1)
        self.assertEqual(snap['development_retries'],0)
    def test_stale_workspace_and_lost_ack(self):
        self.prepared_existing()
        for obj,field,value in [(self.current,'retiring',True),(self.current,'retired',True),(self.current.continuations,'booked','b'*64)]:
            before=getattr(obj,field)
            try:
                outcome=self.wait_and_modify(lambda:setattr(obj,field,value))
            finally:
                setattr(obj,field,before)
            snap=self.snapshot()
            emit('workspace_change',field=field,outcome=outcome,**snap)
            self.assertEqual(snap['requests'],0)
        gate=Barrier(2)
        def submit():
            gate.wait(timeout=10)
            try:
                self.submit()
                return 'submitted'
            except DENIAL:
                return 'denied'
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:submit(),range(2)))
        self.assertEqual(sorted(results),['denied','submitted'])
        snap=self.snapshot()
        self.assertEqual(snap['remaining'],1)
        self.assertEqual(snap['requests'],1)
        gid,=snap['goals']
        self.host.close()
        self.restart()
        self.body=self.base()
        assigned,=self.action('projects')['items']
        self.assertTrue(assigned['assigned'])
        with self.assertRaises(DENIAL):
            self.existing()
        orig,=project_follow_up.listing(self.desk)['items']
        view=self.s.shelf.inspect(self.key)
        self.assertEqual(project_follow_up.resolve(self.owner.deliberations,self.f.data,view,orig['link']),gid)
        self.reopen()
        self.assertEqual(self.snapshot(),snap)
        conn=self.host.workbench.personal_intake
        rows=conn.handle(None,None)['items']
        row,=[r for r in rows if r.get('goalId')==gid]
        prev=conn.handle(row['ref'],None)
        self.assertEqual(prev['goalId'],gid)
        self.assertFalse(prev['changedSinceOrder'])
        self.assertEqual(conn.handle(row['ref'],dict(preview=prev['preview']))['id'],gid)
        self.assertEqual(self.snapshot(),snap)
        emit('double_submit_restart_legacy_intake',outcomes=sorted(results),resolved=gid,**snap)
    def test_program_pair(self):
        # Official ephemeral service credentials, no execution of service, author or reviewer.
        root=text_programs.location(self.s.profile)
        root.mkdir(mode=0o700)
        pair={r:engineering.create(root/r,r,*text_scope.PROGRAMS[r],service=True) for r in ('engineer','reviewer')}
        binding=text_programs._record(self.app.owner,pair)
        _publish(root/'binding.json',binding)
        _publish(self.s.profile/text_programs.PIN,digest(binding))
        self.desk.shelf.programs=text_programs.binding(self.s.profile,self.app.owner)
        raw='这是资料。\n'.encode()
        form=dict(self.s.form,**pair,files=[dict(path='说明.md',size=len(raw),sha256=sha256(raw).hexdigest())])
        registered=self.s.shelf.preview(form)
        self.assertEqual(registered['engineer'],pair['engineer'])
        for replacement in (pair,dict(engineer=pair['engineer']),dict(reviewer=pair['reviewer']),dict(reviewer=self.f.author.person)):
            with self.assertRaises(DENIAL):
                self.action('prepare',form=dict(self.s.form,files=form['files'],**replacement))
        data=self.s.shelf.create(form,registered['preview'],[b64encode(raw).decode()])
        self.assertEqual(self.action('projects'),dict(items=[],blocked=0))
        with self.assertRaises(DENIAL):
            self.action('preview',id=registered['id'])
        self.assertFalse((data/'work').exists())
        emit('reserved_program_identities',fullPairDenied=True,mixedDenied=True,listed=False,workCreated=False)
    def test_seal_outside_commit(self):
        self.new()
        self.mount()
        register=ledger._register
        def replace_after_register(mgr,db,*args,**kw):
            ref=register(mgr,db,*args,**kw)
            self.assertTrue(db.in_transaction)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM development_pending').fetchone()[0],1)
            self.mutate_kit()
            return ref
        with mock.patch.object(ledger,'_register',side_effect=replace_after_register) as hook:
            try:
                outcome=self.submit()
            except DENIAL as exc:
                outcome=type(exc).__name__+':'+str(exc)
            hook.assert_called_once()
        snap=self.snapshot()
        emit('package_changed_after_staging_before_commit',sealIntact=self.seal.intact(),outcome=outcome,**snap)
        self.assertEqual(snap['requests'],0)
        self.assertEqual(snap['development_orders'],0)
        self.assertEqual(snap['development_pending'],0)
        self.assertEqual(snap['remaining'],2)
