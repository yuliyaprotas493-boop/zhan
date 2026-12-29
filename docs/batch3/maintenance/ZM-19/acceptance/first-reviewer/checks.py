"""Black-box commands issued only to a checked, installed ZIP. Temporary test roles."""
from fixture import *
from contextlib import ExitStack
from argparse import ArgumentParser
from copy import deepcopy
from traceback import extract_tb

RECEIVED='独审方已接件，等待实测 · 第 1 轮'
REVIEW='等待独审 · 第 1 轮'
AUTHOR='等待工程作者 · 第 1 轮'
def inventory(root):
    return dict(dirs=sorted(str(p.relative_to(root)) for p in root.rglob('*') if p.is_dir()),files=files(root))
def stamps(root):
    return {str(p.relative_to(root)):(p.stat().st_ino,p.stat().st_mtime_ns) for p in root.rglob('*') if p.is_file()}
def one(rep,g,status):
    assert rep['rc']==0 and rep['orders']==[dict(goal=g,round=1,status=status,**({'trial':rep['orders'][0]['trial']} if status in ('received','existing') else {}))],rep
    return rep['orders'][0].get('trial')
def no_copy(rep):
    assert rep['rc']>0 or all(it['status'] in ('attention','skipped') for it in rep['orders']),rep

class Receiver(Project):
    def initialize(self,stack):
        self.stack=stack
        self.setup()
        self.box=self.folder('inbox')
        self.rec.update(events=[],cases={},snapshots={},basis={},words={})
    def folder(self,name):
        target=self.root/name
        target.mkdir(mode=0o700)
        return target
    def mark(self,event,**extra):
        print(event,flush=True)
        self.rec['events'].append(dict(event=event,at=utc(),**extra))
    def issue_later(self,page,word):
        text=WISH.replace('周报',word)
        page.get_by_role('button',name='记一件事',exact=True).first.click(timeout=60000)
        box=page.locator('textarea:visible')
        box.fill(text)
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/goals'),timeout=90000) as sent:
            page.get_by_role('button',name='交给绽',exact=True).click()
        assert sent.value.ok and sent.value.request.post_data_json['text']==text
        g=sent.value.json()['id']
        assert re.fullmatch('g-[0-9a-f]{10}',g)
        wait_for(self.stage(g)/'order-1.json',90)
        return g
    def new(self,page,word):
        g=self.issue(page) if not self.rec['words'] else self.issue_later(page,word)
        assert g not in self.rec['words']
        self.rec['words'][g]=word
        self.mark('issued-'+word,goal=g,digest=sha((self.stage(g)/'order-1.json').read_bytes()))
        return g
    def send(self,g):
        word=self.rec['words'][g]
        self.respond(g,word)
        wait_for(self.stage(g)/'trial-1.json',90)
        dig=self.check(g)
        self.rec['basis'][g]=dig
        self.mark('trial-'+word,goal=g,digest=dig['trial-1.json'])
        pointer=(self.stage(g)/'trial-1.json').read_bytes()
        ref=json.loads(pointer)
        assert re.fullmatch('[a-f0-9]{64}',ref)
        assert pointer in [json.dumps(ref).encode()+suffix for suffix in (b'',b'\n')]
        self.rec.setdefault('trialRefs',{})[g]=ref
        return ref
    def snapshot(self,label):
        report=self.orders()
        assert report['limit']==4 and len(report['goals'])==len(self.rec['words'])
        assert {row['goal'] for row in report['goals']}==set(self.rec['words'])
        self.rec['snapshots'][label]=dict(orders=report,box=inventory(self.box))
        self.mark('orders-'+label)
        return {row['goal']:row['stage'] for row in report['goals']}
    def launch(self,name,g=None,*,home=None,box=None,wait=None,selection=None,extra=()):
        args=['--data',self.data,'--home',home or self.reviewer,'--originals',self.independent,'--inbox',box or self.box]
        args.extend((['--goal',g] if g else ['--current']) if selection is None else selection)
        if wait is not None:args.extend(['--wait',str(wait)])
        args.extend(extra)
        self.mark('begin-'+name)
        job=subprocess.Popen(self.command('receive-reviews',*args),cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def clean():
            if job.poll() is None:
                job.terminate()
                try:job.communicate(timeout=8)
                except subprocess.TimeoutExpired:
                    job.kill()
                    job.communicate()
        self.stack.callback(clean)
        return name,job
    def collect(self,pair,timeout=120):
        name,job=pair
        out,err=job.communicate(timeout=timeout)
        assert job.returncode>=0 and b'Traceback' not in err
        data={'rc':job.returncode}
        if job.returncode==0:
            rows=json.loads(out)['orders']
            assert isinstance(rows,list)
            data['orders']=[]
            for item in rows:
                assert item['goal'] in self.rec['words'] and item['round']==1
                assert item['status'] in ('received','existing','waiting','attention','skipped')
                rec={k:item[k] for k in ('goal','round','status')}
                if item['status'] in ('received','existing'):
                    assert re.fullmatch('[0-9a-f]{64}',item['trial'])
                    rec['trial']=item['trial']
                data['orders'].append(rec)
        self.rec['cases'][name]=data
        self.mark('end-'+name)
        print(name,data,flush=True)
        return data
    def receive(self,*a,**kw):
        return self.collect(self.launch(*a,**kw))
    def blocked(self,name,g,**kw):
        box=kw.get('box',self.box)
        before=inventory(box)
        old=stamps(box)
        ans=self.receive(name,g,**kw)
        after=inventory(box)
        self.rec['cases'][name].update(before=before,after=after)
        assert after==before and stamps(box)==old
        no_copy(ans)
    def finish(self):
        assert files(self.data/'samples')==expected(BASE)
        final={g:self.check(g) for g in self.rec['words']}
        assert final==self.rec['basis']
        for e in self.rec['events']:
            if e['event'].startswith('issued-'):
                assert e['digest']==final[e['goal']]['order-1.json']
        self.rec.update(final=final,exercisedSources=files(self.source),independent=files(self.independent),
                        samples=files(self.data/'samples'),decision=False,acceptance=False)
    def compare(self,goal,root):
        word=self.rec['words'][goal]
        assert files(root)==expected(revision(word))
        for name in BASE:
            assert not (root/name).samefile(self.independent/name)
            assert not (root/name).samefile(self.data/'samples'/name)
    def rights(self,browser):
        wrong=self.root/'same-name-new-key'
        self.identity(wrong,'reviewer')
        assert len(set(self.rec['keyHashes'].values()))==3
        stop=self.reviewer/'STOP'
        with self.opened(browser,True,True) as page:
            g=self.new(page,'周报')
            assert self.snapshot('author')=={g:AUTHOR}
            one(self.receive('default',g),g,'waiting')
            one(self.receive('zero',g,wait=0),g,'waiting')
            one(self.receive('one-second',g,wait=1),g,'waiting')
            assert not files(self.box)
            op=self.launch('stop-after-start',g,wait=90)
            time.sleep(8)
            assert op[1].poll() is None
            stop.touch(mode=0o600)
            self.mark('stop-set')
            ref=self.send(g)
            no_copy(self.collect(op))
            assert not files(self.box)
            self.blocked('stopped',g)
            stop.unlink()
            self.mark('stop-removed')
            self.blocked('wrong-key',g,home=wrong)
            self.blocked('author-identity',g,home=self.author)
            for k,idx in [('README.md','readme'),('src/title.ts','title')]:
                f=self.independent/k
                data=f.read_bytes()
                f.write_bytes(data.replace(b'Weekly',b'Yearly').replace('月报'.encode(),'季报'.encode()))
                assert f.read_bytes()!=data and len(f.read_bytes())==len(data)
                self.blocked('changed-'+idx,g)
                f.unlink()
                self.blocked('missing-'+idx,g)
                f.write_bytes(data)
            untrusted=self.folder('not-private')
            untrusted.chmod(0o755)
            self.blocked('public-dir',g,box=untrusted)
            occupied=self.folder('not-empty')
            (occupied/'keep.txt').write_text('keep this fixture\n')
            self.blocked('unrelated-file',g,box=occupied)
            for n in (-1,3601,'0.5'):
                self.blocked('invalid-'+str(n),g,wait=n)
            self.blocked('no-selector',g,selection=[])
            self.blocked('both-selectors',g,extra=['--current'])
            assert self.snapshot('before-race')=={g:REVIEW}
            assert not list(self.box.iterdir())
            a=self.launch('race-goal',g,wait=3600)
            b=self.launch('race-current',wait=30)
            assert a[1].poll() is None and b[1].poll() is None
            self.mark('overlap')
            result=[self.collect(op) for op in [a,b]]
            hits=[row for data in result for row in data.get('orders',[]) if row['status']=='received']
            assert hits==[dict(goal=g,round=1,status='received',trial=ref)]
            assert list(self.box.iterdir())==[self.box/ref]
            self.compare(g,self.box/ref)
            stable=stamps(self.box)
            assert self.snapshot('race')=={g:RECEIVED}
            assert one(self.receive('repeat',g),g,'existing')==ref
            self.blocked('other-inbox',g,box=self.folder('other'))
            assert stamps(self.box)==stable
        with self.opened(browser):
            assert one(self.receive('restarted',g),g,'existing')==ref
            assert stamps(self.box)==stable
            assert self.snapshot('restarted')=={g:RECEIVED}
            self.rec['unchangedCopyOnRetry']=True
            copy=self.box/ref
            x=copy/'README.md'
            x.write_text('Changed report labels.\n')
            self.blocked('edited-copy',g)
            x.unlink()
            self.blocked('lost-copy-file',g)
            copy.rename(self.root/'retained-copy')
            self.blocked('missing-copy',g)
            self.blocked('other-after-loss',g,box=self.folder('other-after'))
            self.snapshot('after-loss')
        self.finish()
    def scope(self,browser,*,dry=False):
        with self.opened(browser,True,True) as page:
            a=self.new(page,'周报')
        with self.opened(browser,False,True) as page:
            b=self.new(page,'季报')
            assert self.snapshot('pair')=={a:AUTHOR,b:AUTHOR}
            if not dry:
                one(self.receive('chosen-pending',a),a,'waiting')
                op=self.launch('current-pair',wait=360)
                time.sleep(8)
                assert op[1].poll() is None
                self.mark('active-before-first-return')
            ra=self.send(a)
            if not dry:
                wait_for(self.box/ra/'README.md',90)
                self.compare(a,self.box/ra)
                assert op[1].poll() is None
                self.mark('first-received-before-later-order')
        with self.opened(browser,False,True) as page:
            c=self.new(page,'年报')
            rc=self.send(c)
            if not dry:
                assert op[1].poll() is None
                assert self.snapshot('later-ready')=={a:RECEIVED,b:AUTHOR,c:REVIEW}
                assert not (self.box/rc).exists()
            rb=self.send(b)
            if not dry:
                received=self.collect(op)
                assert received['rc']==0 and len(received['orders'])==2
                assert {r['goal']:r['status'] for r in received['orders']}=={a:'received',b:'received'}
                assert {r['goal']:r['trial'] for r in received['orders']}=={a:ra,b:rb}
                assert {p.name for p in self.box.iterdir()}=={ra,rb}
                self.compare(a,self.box/ra)
                self.compare(b,self.box/rb)
                assert self.snapshot('pair-only')=={a:RECEIVED,b:RECEIVED,c:REVIEW}
                stable=stamps(self.box)
                assert one(self.receive('chosen-replay',a),a,'existing')==ra
                assert stamps(self.box)==stable
            d=self.root/'manual'
            t=self.cli('inspect',*self.details(c),'--destination',d)
            assert t['round']==1 and t['trial']==rc and t['original']==WISH.replace('周报','年报')
            self.compare(c,d)
            self.rec['manual']=files(d)
            if not dry:
                self.blocked('manual-first',c)
                assert stamps(self.box)==stable
                assert self.snapshot('manual')=={a:RECEIVED,b:RECEIVED,c:REVIEW}
            else:
                assert self.snapshot('dry')=={a:REVIEW,b:REVIEW,c:REVIEW}
        self.finish()

def main():
    parser=ArgumentParser()
    parser.add_argument('app',type=Path)
    parser.add_argument('zip',type=Path)
    parser.add_argument('revision')
    parser.add_argument('digest')
    parser.add_argument('mode',choices=['rights','scope','old-preparation'])
    parser.add_argument('dest',type=Path)
    opt=parser.parse_args()
    isolate()
    assert not opt.dest.exists() and sha(opt.zip.read_bytes())==opt.digest
    dry=opt.mode=='old-preparation'
    assert (opt.digest=='7c6d53cea6da447fd1b4e150c97ecd4ae86995fe1cf67676ec7a04744fd5d660')==dry
    rec=dict(start=utc(),archive=opt.digest,mode=opt.mode,script=sha(Path(__file__).read_bytes()),fixture=BASE,wish=WISH)
    try:
        with TemporaryDirectory() as temp, ExitStack() as stack:
            kit=Receiver(opt.app.resolve(),Path(temp),rec)
            rec['package']=kit.cli('check')
            assert rec['package']['revision']==opt.revision
            kit.initialize(stack)
            with chromium() as browser:
                if opt.mode=='rights':kit.rights(browser)
                else:kit.scope(browser,dry=dry)
        rec['complete']=True
    except Exception as err:
        rec.update(complete=False,error=type(err).__name__,lines=[e.lineno for e in extract_tb(err.__traceback__) if Path(e.filename).name in ('fixture.py','checks.py')])
        print(rec['error'],rec['lines'],flush=True)
    finally:
        rec['finish']=utc()
        save(opt.dest,rec)
    if not rec['complete']:sys.exit(1)
if __name__=='__main__':main()
