"""Recreate the published morning-report fixture in disposable, independent directories."""
from pathlib import Path
from hashlib import sha256
from contextlib import contextmanager
from datetime import datetime, timezone
import json, os, subprocess, sys, time, re
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from test_zhan_project_kit import serve, connected, submit, wait_for

WISH='把报表标题中的「月报」改为「周报」，保留英文说明。'
BASE={'src/title.ts':"export const label = '月报';\n",'README.md':'Weekly report labels.\n'}
def revision(next_word='周报'):
    return dict(BASE, **{'src/title.ts': BASE['src/title.ts'].replace('月报',next_word)})
def sha(data):
    return sha256(data).hexdigest()
def files(path):
    paths=list(path.rglob('*'))
    assert not any(p.is_symlink() for p in paths)
    return {str(p.relative_to(path)):sha(p.read_bytes()) for p in sorted(paths) if p.is_file()}
def expected(content):
    return {k:sha(v.encode()) for k,v in content.items()}
def utc():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def save(path,data):
    s=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    assert not re.search(r'/workspace/|#launch=|https?://|PRIVATE KEY|\b(?:cookie|secret|token)\b',s,re.I)
    with path.open('x') as f:f.write(s)
def isolate():
    assert not sys.flags.optimize
    os.umask(0o077)
    t=Path(os.environ['TMPDIR']).resolve(strict=True)
    assert t==Path(os.environ['HOME']).resolve(strict=True)
    os.environ.clear()
    os.environ.update(HOME=str(t),TMPDIR=str(t),PATH=os.defpath,LANG='C.UTF-8')
class Project:
    def __init__(self,app,root,record):
        self.app=app
        self.root=root
        self.rec=record
        self.data=root/'project'
        self.reviewer=root/'reviewer'
        self.author=root/'engineer'
        self.source=root/'晨间报表'
        self.independent=root/'independent'
        self.rec['commands']=[]
        self.rec['liveDispatch']=[]
    def command(self,op,*args):
        return [sys.executable,'-IB',self.app,op,*map(str,args)]
    def cli(self,op,*args,fail=False):
        assert op in ('check','identity','orders','checkout','submit','inspect')
        run=subprocess.run(self.command(op,*args),capture_output=True,timeout=180,cwd=self.root)
        self.rec['commands'].append(dict(command=op,rc=run.returncode,at=utc()))
        assert (run.returncode!=0)==fail,(op,run.returncode)
        if not fail:return json.loads(run.stdout)
    def setup(self):
        for d in self.source,self.independent:
            for k,v in BASE.items():
                path=d/k
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_bytes(v.encode())
        assert all(not (self.source/k).samefile(self.independent/k) for k in BASE)
        self.rec['originals']=files(self.independent)
        assert self.rec['originals']==files(self.source)==expected(BASE)
        self.rec['keyHashes']={}
        for actor in self.reviewer,self.author:
            self.identity(actor,actor.name)
        assert len(set(self.rec['keyHashes'].values()))==2
    def identity(self,home,role):
        public=self.cli('identity','--role',role,'--member','fixture-'+role,'--family','test-'+role,'--home',home)['public']
        assert Path(public)==home/'public.json'
        self.rec['keyHashes'][home.name]=sha(json.loads(Path(public).read_bytes())['public_key'].encode())
    @contextmanager
    def opened(self,browser,first=False,issue=False):
        args=['--source',self.source,'--engineer',self.author/'public.json','--reviewer',self.reviewer/'public.json','--orders','4'] if first else []
        with serve(self.app,self.data,*args,timeout=90) as link:
            with connected(browser,link,1280,allow=['goals'] if issue else []) as (page,posts):
                live=page.evaluate('async()=> (await fetch("/api/stage-e/integration")).json()').get('liveDispatch')
                assert live is False
                self.rec['liveDispatch'].append(live)
                yield page
                assert posts==(['launch','goals'] if issue else ['launch'])
    def issue(self,page,word='周报'):
        goal=submit(page,WISH.replace('周报',word))
        wait_for(self.stage(goal)/'order-1.json')
        return goal
    def stage(self,goal):
        return self.data/'work/goals'/goal
    def details(self,goal):
        return ['--data',self.data,'--goal',goal,'--home',self.reviewer,'--originals',self.independent]
    def respond(self,goal,word='周报'):
        args=['--data',self.data,'--goal',goal,'--home',self.author]
        d=self.root/('revision-'+goal)
        o=self.cli('checkout',*args,'--destination',d)
        assert o['round']==1 and o['original']==WISH.replace('周报',word) and o['previous'] is None
        assert files(d)==expected(BASE)
        (d/'src/title.ts').write_text(revision(word)['src/title.ts'])
        assert files(d)==expected(revision(word))
        self.cli('submit',*args,'--order',o['order'],'--revision',d,'--summary','报表标题改为'+word,
              '--why','报表按'+word[0]+'发行一次','--accept','标题按'+word[0]+'展示，英文说明保持不变')
        self.rec.setdefault('changes',{})[goal]=files(d)
    def orders(self):
        return self.cli('orders','--data',self.data)
    def check(self,goal):
        stage=self.stage(goal)
        assert all(not (stage/p).exists() for p in ['acceptance.json','approved-plan.json','meta.json'])
        assert list(stage.glob('order-*.json'))==[stage/'order-1.json']
        assert list(stage.glob('trial-*.json'))==[stage/'trial-1.json']
        assert files(self.source)==files(self.independent)==expected(BASE)
        return {k:sha((stage/k).read_bytes()) for k in ['order-1.json','trial-1.json']}
@contextmanager
def chromium():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--disable-background-networking','--no-first-run','--disable-sync'])
        try:yield browser
        finally:browser.close()
