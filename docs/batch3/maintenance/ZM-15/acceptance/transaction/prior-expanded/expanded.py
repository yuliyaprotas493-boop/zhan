from intake import *
import fcntl
class Expanded(Contract):
    def mutate_kit(self):
        self.assertTrue(self.seal.intact())
        p=self.seal.root/'README.md'
        p.write_bytes(p.read_bytes()+b'\n')
        self.assertFalse(self.seal.intact())
    def test_seal_before_publish(self):
        form=self.s.form
        view=self.action('prepare',form=form)
        approved=dict(form=form,preview=view['project']['preview'],contents=self.s.contents)
        entered=Event()
        flock=fcntl.flock
        def observe(fd,operation):
            if operation==fcntl.LOCK_EX and os.path.samestat(os.fstat(fd),self.s.profile.stat()):
                entered.set()
            return flock(fd,operation)
        with ThreadPoolExecutor(1) as pool:
            fd=os.open(self.s.profile,os.O_DIRECTORY|os.O_RDONLY)
            try:
                flock(fd,fcntl.LOCK_SH)
                with mock.patch.object(fcntl,'flock',side_effect=observe):
                    future=pool.submit(self.action,'create',**approved)
                    self.assertTrue(entered.wait(20))
                    self.assertFalse(future.done())
                    self.mutate_kit()
            finally:
                os.close(fd)
            try:
                result=future.result(timeout=30)
            except DENIAL as exc:
                outcome=type(exc).__name__+':'+str(exc)
            else:
                outcome='created'
        path=self.s.shelf.root/view['project']['id']/'project'
        emit('package_change_before_publication',sealIntact=self.seal.intact(),outcome=outcome,published=path.exists(),workExists=(path/'work').exists())
        self.assertFalse(path.exists())
    def prepared_existing(self):
        self.new()
        self.mount()
        self.host.close()
        self.restart()
        self.body=self.base()
        self.existing()
        self.assertFalse(self.shift.commission.first)
        self.mount()
    def test_seal_existing(self):
        self.prepared_existing()
        outcome=self.wait_and_modify(self.mutate_kit)
        snap=self.snapshot()
        emit('package_change_existing_during_sqlite_wait',sealIntact=self.seal.intact(),outcome=outcome,**snap)
        self.assertEqual(snap['development_orders'],0)
    def reappoint(self):
        manager=self.host.changes
        reg=manager.registry
        member=team(reg)['engineering']['holder']
        previous=team(reg,include_terms=True)['engineering']['term']
        for action,kw in [('release',{}),('appoint',dict(seatId='core.engineering'))]:
            version=office(reg,member)['version']
            change_office(reg,member,dict(action=action,version=version,requestId='zm15-'+action,**kw),authorize=manager.check)
        self.assertEqual(team(reg)['engineering']['holder'],member)
        self.assertNotEqual(team(reg,include_terms=True)['engineering']['term'],previous)
    def test_existing_grant_and_materials(self):
        self.prepared_existing()
        for rel in ('samples/src/view.css','engineer.json','reviewer.json','project.json'):
            path=self.f.data/rel
            raw=path.read_bytes()
            def modify():
                path.write_bytes(b'updated\n' if rel.endswith('css') else b'{}')
            try:
                outcome=self.wait_and_modify(modify)
            finally:
                path.write_bytes(raw)
            snap=self.snapshot()
            emit('grant_or_source_change_existing',file=rel,outcome=outcome,**snap)
            self.assertEqual(snap['development_orders'],0)
        outcome=self.wait_and_modify(self.reappoint)
        snap=self.snapshot()
        emit('same_person_reappointed',outcome=outcome,**snap)
        self.assertEqual(snap['development_orders'],0)
    def checked_receipt(self,gid):
        import runpy
        self.assertEqual(self.host.view(gid)['development']['original'],NEW)
        self.assertEqual(self.host.view(gid)['development']['calls'],[])
        self.host.changes.queue._step(gid)
        ls=runpy.run_path(str(KIT/'start.py'))['orders'](self.f.data)
        self.assertEqual(len(ls['goals']),1)
        self.assertEqual(ls['goals'][0]['goal'],gid)
        self.assertIn('等待工程作者',ls['goals'][0]['stage'])
        wrong=self.s.home/'wrong'
        engineering.create(wrong,'engineer','test-other','other-fixture')
        intruder=engineering.Operator(wrong,'engineer')
        for op in (intruder,self.f.reviewer):
            with self.assertRaises(DENIAL):
                engineering.checkout(self.f.data,gid,op,self.s.home/'blocked')
            self.assertFalse((self.s.home/'blocked').exists())
        dest=self.s.home/'received'
        order,guidance=engineering.checkout_with_guidance(self.f.data,gid,self.f.author,dest)
        self.assertEqual(guidance,[])
        self.assertEqual(order['original'],NEW)
        self.assertEqual(order['engineer'],self.f.author.person)
        self.assertEqual(order['reviewer'],self.f.reviewer.person)
        self.assertEqual(order['author'],self.host.changes.mandate(gid)['team']['engineering']['holder'])
        files={str(p.relative_to(dest)):p.read_bytes() for p in dest.rglob('*') if p.is_file()}
        expected={r['path']:raw for r,raw in zip(self.s.form['files'],self.s.raw)}
        self.assertEqual(files,expected)
        for f in self.f.data.rglob('*'):
            if f.is_file():
                raw=f.read_bytes()
                for s in (PREV,PRIVATE,DISC,self.note['id']):
                    self.assertNotIn(s.encode(),raw)
                    self.assertNotIn(json.dumps(s)[1:-1].encode(),raw)
        self.assertFalse(list(self.f.data.rglob('acceptance.json')))
        emit('checkout',orders=ls,originalMatches=order['original']==NEW,
             received={p:sha256(raw).hexdigest() for p,raw in files.items()},calls=[],receiptCount=1,wrongIdentityBlocked=True)
    def test_disconnect_recover_and_rewrite(self):
        first=self.new()
        key=self.key
        self.restart()
        old=self.body
        self.body=self.base()
        self.assertNotEqual(old['session'],self.body['session'])
        with self.assertRaises(DENIAL):
            self.action('create',**first)
        listing=self.action('projects')
        self.assertEqual(len(listing['items']),1)
        self.assertEqual(listing['items'][0]['id'],key)
        self.assertFalse(listing['items'][0]['assigned'])
        self.assertFalse(self.f.work.exists())
        self.existing()
        self.assertTrue(self.shift.commission.first)
        self.mount()
        self.assertEqual(self.snapshot()['remaining'],2)
        emit('restart_after_shelf_publish',registered=1,firstOpen=True,**self.snapshot())
        with mock.patch.object(ledger,'_project',side_effect=OSError('interrupted after durable COMMIT')):
            with self.assertRaises(OSError):
                self.submit()
        before=self.snapshot()
        gid,=before['goals']
        self.assertEqual(before['development_pending'],1)
        self.assertEqual(before['remaining'],1)
        self.host.close()
        self.restart()
        self.body=self.base()
        listed=self.action('projects')
        self.assertEqual(len(listed['items']),1)
        self.assertTrue(listed['items'][0]['assigned'])
        self.assertEqual(listed['items'][0]['remaining'],1)
        with self.assertRaises(DENIAL):
            self.existing()
        self.assertEqual(self.s.shelf.inspect(key)['remaining'],1)
        follow=project_follow_up.listing(self.desk)
        emit('restart_after_commit_before_publication',assigned=True,followUpBlocked=follow['blocked'],**before)
        self.reopen()
        self.assertEqual(self.snapshot(),dict(before,development_pending=0))
        self.checked_receipt(gid)
        self.host.close()
        self.restart()
        self.body=self.base()
        self.assertTrue(self.action('projects')['items'][0]['assigned'])
        orig=project_follow_up.listing(self.desk)['items'][0]
        self.assertEqual(orig['topicId'],self.note['id'])
        view=self.s.shelf.inspect(key)
        focus=project_follow_up.resolve(self.owner.deliberations,self.f.data,view,orig['link'])
        self.assertEqual(focus,gid)
        self.note=self.change(self.note,'revise',text='重写保留在个人空间')
        self.body=self.base()
        self.assertTrue(self.action('projects')['items'][0]['assigned'])
        with self.assertRaises(DENIAL):
            self.existing()
        newer=project_follow_up.listing(self.desk)['items'][0]
        self.assertTrue(newer['changed'])
        self.assertEqual(project_follow_up.resolve(self.owner.deliberations,self.f.data,view,newer['link']),gid)
        emit('rewrite_after_cold_restart',originalGoal=gid,remaining=view['remaining'],assigned=True,changed=newer['changed'])
    def test_read_scope_and_eligibility(self):
        self.new()
        self.mount()
        self.host.close()
        self.restart()
        self.body=self.base()
        other=dict(self.s.form,title='工程乙')
        v=self.s.shelf.preview(other)
        data=self.s.shelf.create(other,v['preview'],self.s.contents)
        other_source=data/'samples'
        original=self.f.data/'samples'
        previous_read=self.owner.deliberations._read
        notes=[]
        paths=[]
        def read_note(db,topic):
            notes.append(topic)
            return previous_read(db,topic)
        def audit(event,args):
            if event=='open' and isinstance(args[0],(str,bytes)):
                p=Path(os.fsdecode(args[0]))
                if p.is_relative_to(other_source) or p.is_relative_to(original):
                    paths.append(p)
        sys.addaudithook(audit)
        with mock.patch.object(self.owner.deliberations,'_read',side_effect=read_note):
            ls=self.action('projects')
            self.assertEqual(len(ls['items']),2)
            self.assertEqual(paths,[])
            self.assertEqual(notes,[self.note['id']])
            view=self.action('preview',id=self.key)
            self.assertTrue(any(p.is_relative_to(original) for p in paths))
            self.assertFalse(any(p.is_relative_to(other_source) for p in paths))
            self.assertEqual(set(notes),{self.note['id']})
            with self.assertRaises(DENIAL):
                self.action('open',id=v['id'],preview=view['project']['preview'])
        self.note=self.change(self.note,'option',option='只改变修订号')
        self.body=self.base()
        with self.assertRaises(DENIAL):
            self.action('open',id=self.key,preview=view['project']['preview'])
        for kind,extra,restore in [('visibility',{'hidePreview':True},('visibility',{'hidePreview':False})),('pause',{},('resume',{})),('withdraw',{},None)]:
            self.note=self.change(self.note,kind,**extra)
            self.body=self.base()
            for op,kw in [('projects',{}),('prepare',dict(form=self.s.form)),('preview',dict(id=self.key))]:
                with self.assertRaises(DENIAL):
                    self.action(op,**kw)
            if restore:
                self.note=self.change(self.note,restore[0],**restore[1])
        self.assertEqual(self.s.shelf.inspect(self.key)['remaining'],2)
        emit('read_scope',unselectedReads=0,otherIdeasRead=0,remaining=2,denied=['cross-project','stale revision','hide','pause','withdraw'])
