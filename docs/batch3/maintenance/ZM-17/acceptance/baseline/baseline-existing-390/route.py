"""Independent browser check. Only temporary fixtures. Never issue a verdict or accept delivery."""
from contextlib import contextmanager
import os, sys, subprocess, time, json, hashlib, re, shutil, traceback
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright, expect
from test_zhan_personal_start import desktop

ROOT = Path(__file__).resolve().parent
BASE = Path('/opt/zhan-history/site-10/zhan-project-f8aff785/zhan-project/start.py')
ROLE = ('engineer','reviewer')
def sha(raw): return hashlib.sha256(raw).hexdigest()
def utc(): return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def digest_files(path):
    return {p.relative_to(path).as_posix():sha(p.read_bytes()) for p in sorted(path.rglob('*')) if p.is_file()}
def digest_expected(files): return {k:sha(v.encode()) for k,v in sorted(files.items())}
def safe_text(s):
    return re.sub(r'https?://\S+|#launch=\S+|/workspace/\S+|[a-zA-Z0-9_-]{43,}={0,2}', '[已隐去]',s)

class Kit:
    def __init__(self,app,home,width,out,case):
        self.app,self.home,self.out,self.case=app,home,out,case
        self.width=width
        self.env=dict(HOME=str(home),TMPDIR=str(home),LANG='C.UTF-8',PATH=os.defpath)
        self.rec=dict(start=utc(),case=case,width=width,height=844 if width==390 else 900,
                      fixture=True, sessions=[], actions=[], requests=[], screens={},blocked=[], pageErrors=[],commands=[])
        self.phase='prepare'
        self.n=0
        self.page=None
        self.goal=None
        self.project=None
        self.title='晨间报表'
        self.wish='把报表标题中的「月报」改为「周报」，保留英文说明。'
        self.files={'src/title.ts':"export const label = '月报';\n",'README.md':'Weekly report labels.\n'}
        self.changed=dict(self.files)
        self.changed['src/title.ts']=self.files['src/title.ts'].replace('月报','周报')
        self.limit=4

    def report(self):
        totals={}
        for group in dict.fromkeys(a['phase'] for a in self.rec['actions']):
            actions=[a['kind'] for a in self.rec['actions'] if a['phase']==group]
            totals[group]=dict(buttons=sum(k in ('navigate','confirm') for k in actions),
                               navigation=actions.count('navigate'),confirmations=actions.count('confirm'),
                               choices=actions.count('file'),fields=actions.count('type'))
        self.rec['counts']=totals
        self.rec['buttonsFromHome']=sum(totals.get(group,{}).get('buttons',0) for group in ('save','dispatch','relay'))
        self.rec['buttonsFromSavedIdea']=sum(totals.get(group,{}).get('buttons',0) for group in ('dispatch','relay'))
        self.rec['time']=utc()
        text=json.dumps(self.rec,ensure_ascii=False,indent=2)+'\n'
        assert not re.search(r'#launch=|http://|https://|/workspace/|PRIVATE KEY|\b(?:token|secret|cookie)\b',text,flags=re.I)
        (self.out/'result.json').write_text(text)
    def cli(self,op,*args):
        assert op in ('check','identity','orders','checkout','submit','inspect')
        result=subprocess.run([sys.executable,'-IB',self.app,op,*args],cwd=self.home,env=self.env,capture_output=True,timeout=180)
        self.rec['commands'].append(dict(command=op,exit=result.returncode,time=utc()))
        if result.returncode:
            raise RuntimeError('CLI failed: '+op+': '+safe_text(result.stderr.decode(errors='replace')[-240:]))
        return json.loads(result.stdout)
    def init(self):
        self.rec['package']=self.cli('check')
        archive=self.app.parent.parent/(self.app.parent.parent.name+'.zip')
        if archive.is_file(): self.rec['archiveSha256']=sha(archive.read_bytes())
        self.rec['sources']=digest_expected(self.files)
        self.rec['fixtureFiles']=self.files
        self.rec['wish']=self.wish
        self.rec['title']=self.title
        for d in ('source','independent'):
            for name,text in self.files.items():
                f=self.home/d/name
                f.parent.mkdir(parents=True,exist_ok=True)
                f.write_text(text)
        self.identities={}
        for role in ROLE:
            pub=Path(self.cli('identity','--role',role,'--member','fixture-'+role,'--family','test-'+role,
                              '--home',self.home/role)['public'])
            assert pub.resolve()==self.home/role/'public.json'
            self.identities[role]=json.loads(pub.read_bytes())
        assert self.identities['engineer']['public_key']!=self.identities['reviewer']['public_key']
        self.rec['testPublicKeys']={r:sha(self.identities[r]['public_key'].encode()) for r in ROLE}
        self.report()
    def guard(self,route):
        req=route.request
        u=urlsplit(req.url)
        if u.hostname=='127.0.0.1' and u.scheme=='http' and u.port and not u.fragment:
            if req.method in ('GET','HEAD'): return route.continue_()
            op=u.path.split('/')[-1]
            if req.method=='POST' and u.path.startswith('/api/stage-e/') and op in ('launch','deliberations','projects','prepare','preview','create','open','reopen','return','continue','stop','events'):
                return route.continue_()
        self.rec['blocked'].append(req.method)
        return route.abort()
    def observed(self,response):
        if response.request.method=='POST':
            op=urlsplit(response.url).path.rsplit('/',1)[-1]
            if not re.fullmatch('[a-z-]{1,32}',op):op='other'
            self.rec['requests'].append(dict(time=utc(),op=op,status=response.status))
    @contextmanager
    def session(self):
        entry={}
        self.rec['sessions'].append(entry)
        with desktop(self.app,self.home,entry,cold=False,default_data=True) as link:
            p=self.page=self.browser.new_page(viewport=dict(width=self.width,height=self.rec['height']),
                is_mobile=self.width==390,has_touch=self.width==390,service_workers='block',timezone_id='Asia/Shanghai')
            p.set_default_timeout(35000)
            p.route('**/*',self.guard)
            p.route_web_socket('**/*',lambda ws:(self.rec['blocked'].append('ws'),ws.close()))
            p.on('response',self.observed)
            p.on('pageerror',lambda error:self.rec['pageErrors'].append(type(error).__name__))
            try:
                try: p.goto(link,wait_until='commit')
                except Exception: raise RuntimeError('Launch handoff failed') from None
                self.wait('工程项目')
                assert '#' not in p.url
                yield
                assert not self.rec['blocked']
                assert not self.rec['pageErrors']
            except Exception:
                try: self.shot('interrupted')
                except Exception: pass
                raise
            finally: p.close()
        assert entry.get('exit')==0
        self.page=None
        self.report()
    def button(self,label,scope=None):
        return (scope if scope is not None else self.page).get_by_role('button',name=label,exact=True).first
    def wait(self,label,timeout=35000):
        self.button(label).wait_for(state='visible',timeout=timeout)
    def action(self,label,kind):
        item=dict(phase=self.phase,kind=kind,label=label,time=utc())
        self.rec['actions'].append(item)
        print(self.case,self.width,self.phase,kind,label,flush=True)
        self.report()
    def click(self,label,confirm=False,control=None):
        target=control if control is not None else self.button(label)
        target.wait_for(state='visible')
        if self.width==390: target.tap()
        else: target.click()
        self.action(label,'confirm' if confirm else 'navigate')
    def shot(self,tag):
        p=self.page
        assert not p.is_closed() and '#' not in p.url
        p.wait_for_timeout(130)
        assert '#' not in p.url
        raw=p.locator('body').inner_text()
        assert 'http://' not in raw and '#launch' not in raw and '/workspace/' not in raw
        key=f'{self.n:02d}-{tag}'
        self.n+=1
        p.screenshot(path=self.out/(key+'.png'),animations='disabled')
        self.rec['screens'][key]=dict(time=utc(),documentOverflow=p.evaluate('document.documentElement.scrollWidth-innerWidth'),
                                      text=safe_text(raw).splitlines())
        self.report()
    def form(self):
        p=self.page
        for label,val in [('项目名称',self.title),('工单上限',str(self.limit))]:
            p.get_by_label(label,exact=True).fill(val)
            self.action(label,'type')
        for label,path in [('选择源码目录','source'),('工程作者公开身份','engineer/public.json'),('独审员公开身份','reviewer/public.json')]:
            p.get_by_label(label,exact=True).set_input_files(self.home/path)
            self.action(label,'file')
        self.click('核对授权范围')
    def new_project(self):
        roots=[p for p in (self.home/'.local/share/zhan').glob('zhan-projects-*/*/project') if p.is_dir()]
        assert len(roots)==1 and roots[0].resolve().is_relative_to(self.home)
        self.project=roots[0]
    def orders(self):
        orders=self.cli('orders','--data',self.project)
        assert orders['limit']==self.limit
        return orders
    def back(self,authorize):
        self.click('菜单与对话')
        self.click('返回个人空间')
        label='返回并接收回件' if authorize else '确认返回个人空间'
        self.wait(label)
        if authorize:self.shot('grant')
        self.click(label,True)
        self.wait('工程项目',120000)
    def register(self):
        self.click('工程项目')
        self.click('新建工程')
        self.form()
        self.click('授权并新建工程',True)
        self.wait('从个人空间选择',90000)
        self.new_project()
        self.back(False)
        self.rec['beforeIdea']=self.orders()
        assert self.rec['beforeIdea']['goals']==[]
    def save(self):
        self.phase='save'
        self.click('说说我的想法')
        self.page.locator('textarea:visible').fill(self.wish)
        self.action('原话','type')
        self.click('仅讨论')
        self.wait('交给受托工程')
        expect(self.page.locator('.discussion')).to_contain_text(self.wish)
        self.shot('saved')
    def preview(self,new):
        self.phase='dispatch'
        self.click('交给受托工程')
        self.click('新建工程' if new else self.title)
        if new:self.form()
        label='授权新建并交办' if new else '打开并交办'
        self.wait(label)
        self.shot('preview')
        self.button(label).scroll_into_view_if_needed()
        self.shot('confirm')
        body=self.page.get_by_role('dialog').last.inner_text()
        fields=[self.wish,self.title,*self.files]
        fields.extend(self.identities[r][k] for r in ROLE for k in ('member','public_key'))
        self.rec['previewAllSourcesAndIdentities']=all(s in body for s in fields)
        if new:
            assert not list((self.home/'.local/share/zhan').glob('zhan-projects-*/*/project'))
        else:
            self.rec['beforeConfirm']=self.orders()
            assert self.rec['beforeConfirm']==self.rec['beforeIdea']
        return label
    def issued(self):
        self.new_project()
        orders=self.rec['issued']=self.orders()
        goal,=orders['goals']
        self.goal=goal['goal']
        assert re.fullmatch('g-[a-f0-9]{10}',self.goal)
        self.stage=self.project/'work/goals'/self.goal
        self.wait_file(self.stage/'order-1.json')
        self.rec['orderSha256']=sha((self.stage/'order-1.json').read_bytes())
        self.report()
    def wait_file(self,path,timeout=90):
        start=time.monotonic()
        while not path.exists() and time.monotonic()-start<timeout:
            if self.page is not None:self.page.wait_for_timeout(200)
            else:time.sleep(.2)
        assert path.is_file(),path.name
        return round((time.monotonic()-start)*1000)
    def original_menu(self):
        p=self.page
        task=p.get_by_role('dialog',name='详情',exact=True)
        expect(task).to_contain_text(self.wish,timeout=90000)
        self.shot('order')
        self.phase='relay'
        if not self.button('菜单与对话').is_visible():self.click('返回工作台')
        self.back(True)
        self.shot('home')
    def submit(self):
        d=self.home/'revision'
        args=['--data',self.project,'--goal',self.goal,'--home',self.home/'engineer']
        o=self.cli('checkout',*args,'--destination',d)
        assert o['original']==self.wish and o['round']==1 and o['previous'] is None
        assert digest_files(d)==self.rec['sources']
        self.rec['checkout']=dict(goal=self.goal,round=o['round'],original=o['original'],files=digest_files(d))
        (d/'src/title.ts').write_text(self.changed['src/title.ts'])
        assert digest_files(d)==digest_expected(self.changed)
        self.cli('submit',*args,'--order',o['order'],'--revision',d,'--summary','报表标题改为周报',
                 '--why','报表发布频率为每周一次','--accept','标题按周展示，英文说明保持不变')
        self.rec['submitted']=dict(time=utc(),files=digest_files(d))
        self.report()
    def inspect(self):
        self.rec['trialWaitMs']=self.wait_file(self.stage/'trial-1.json')
        d=self.home/'review-copy'
        t=self.cli('inspect','--data',self.project,'--goal',self.goal,'--home',self.home/'reviewer',
                   '--originals',self.home/'independent','--destination',d)
        assert t['original']==self.wish and t['round']==1
        assert digest_files(d)==digest_expected(self.changed)
        self.rec['inspection']=dict(goal=self.goal,round=t['round'],original=t['original'],files=digest_files(d),
            trialSha256=sha((self.stage/'trial-1.json').read_bytes()),independentOriginals=digest_files(self.home/'independent'))
        card=self.page.locator('.wish-row').filter(has_text=self.wish).first
        try:
            expect(card).to_contain_text('独审',timeout=18000)
            self.rec['visibleReview']=True
        except AssertionError:
            self.rec['visibleReview']=False
        self.shot('after-inspect')
    def finish(self):
        assert digest_files(self.home/'source')==digest_files(self.home/'independent')==self.rec['sources']
        assert digest_files(self.project/'samples')==self.rec['sources']
        assert sha((self.stage/'order-1.json').read_bytes())==self.rec['orderSha256']
        assert not (self.stage/'acceptance.json').exists()
        assert not (self.stage/'approved-plan.json').exists()
        assert list(self.stage.glob('order-*.json'))==[self.stage/'order-1.json']
        orders=self.rec['end']=self.orders()
        goal,=orders['goals']
        assert goal['goal']==self.goal
        self.rec.update(unchangedOriginals=True,unchangedOrder=True,userAcceptance=False,reviewDecision=False)
        self.report()
    def scenario(self):
        new=self.case=='new'
        with self.session():
            if not new:self.register()
            self.save()
            label=self.preview(new)
            self.click(label,True)
            self.original_menu()
            self.issued()
            self.phase='check'
            self.submit()
            self.inspect()
        self.finish()

def run():
    assert not sys.flags.optimize
    os.umask(0o077)
    dest,case,width=sys.argv[1:4]
    app=Path(sys.argv[4]).resolve(strict=True) if len(sys.argv)>4 else BASE
    assert re.fullmatch('[a-zA-Z0-9_-]+',dest)
    out=ROOT/dest
    out.mkdir(mode=0o700)
    shutil.copyfile(__file__,out/'route.py')
    with TemporaryDirectory(prefix='zm-',dir=ROOT/'tmp') as tmp:
        kit=Kit(app,Path(tmp),int(width),out,case)
        try:
            kit.init()
            with sync_playwright() as pw:
                kit.browser=pw.chromium.launch(executable_path='/usr/bin/chromium',env=kit.env,
                    args=['--disable-background-networking','--no-first-run','--disable-sync'])
                kit.rec['browser']=kit.browser.version
                try:kit.scenario()
                finally:kit.browser.close()
            kit.rec['completed']=True
            kit.report()
            print('Completed',dest,kit.rec['counts'],flush=True)
        except Exception as exc:
            item=kit.rec['interrupted']=dict(type=type(exc).__name__,
                 trace=[f'{Path(e.filename).name}:{e.lineno}:{e.name}' for e in traceback.extract_tb(exc.__traceback__)],
                 reason=safe_text(str(exc).splitlines()[0])[:260] if str(exc) else '')
            kit.report()
            print('Interrupted',dest,item,flush=True)
            raise SystemExit(1)

if __name__=='__main__':run()
