import sys,os,json,re,subprocess,time
from pathlib import Path
from urllib.parse import urlsplit
from hashlib import sha256
from contextlib import contextmanager
from zipfile import ZipFile
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,'/opt/zhan-history/site-11/scripts')
from test_zhan_project_switch import LocalPage,session,API,SHELF,CREATE,button,BACK
from test_zhan_text_lifecycle import ledger,final
Q=Path(__file__).resolve().parent
app=Path(sys.argv[1]).resolve()/'start.py'
out=Q/"work"
assert out.parent==Q and out.name.isalnum()
out.mkdir(exist_ok=True)
home=Q.parent/"candidate/disposableQA"
assert home.is_dir() and 'candidate/' in str(home)
assert home.resolve()==home and os.getuid()!=0
env=dict(HOME=str(home),TMPDIR=str(home),PATH=os.defpath,LANG='C.UTF-8')
def sha(buf): return sha256(buf).hexdigest()
def cli(*args):
    res=subprocess.run([sys.executable,'-IB',app,*args],cwd=home,env=env,capture_output=True,timeout=140)
    assert res.returncode==0,args[0]
    return json.loads(res.stdout)
manifest=app.parent/'manifest.json'
rev=cli('check')['revision']
assert rev=="2abf4460caca1088297203e62bcee0c49f9887f8"
assert rev==json.loads(manifest.read_bytes())['revision']
def emit(label,**values):
    with (out/'records.jsonl').open('a') as dest: print(json.dumps(dict(event=label,**values),ensure_ascii=False),file=dest)
    print(label,flush=True)
phrases=['把“海棠甲”改成“红海棠”','把“白玉兰乙”改成“玉兰花”','想记录花期丙','把“海棠丁”改成“春日花期”','记录海棠戊花期']
cases=[('独验甲一',0),('独验甲二',0),('独验乙一',1),('补测甲三',0),('补测丁等待',3)]
READY='有回件，请打开原单核对'
def observe(w,label):
    p=w.page
    assert not urlsplit(p.url).fragment
    assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
    p.screenshot(path=out/(label+'.png'))
    emit(label,text=p.locator('body').inner_text().splitlines(),width=p.viewport_size['width'],buttons=p.get_by_role('button').all_inner_texts(),blocked=w.failures)
class Watch(LocalPage):
    def __init__(self,p,url):
        self.path=None
        self.snapshot=[]
        self.actions=[]
        super().__init__(p,url)
    def guard(self,route):
        req=route.request
        url=urlsplit(req.url)
        if req.method=='POST':
            self.actions.append(url.path.rsplit('/',1)[-1] if not url.path.startswith(API+'personal-intake/') else 'issue')
            if self.path and url.scheme=='http' and self.origin==url.netloc and not url.query and not url.fragment and url.path==self.path:
                self.path=None
                return route.continue_()
        return super().guard(route)
    def observe(self,reply):
        path=urlsplit(reply.url).path
        if path==SHELF+'/follow-ups' and reply.ok:
            self.snapshot.append(reply)
        if path==API+'/integration' and reply.ok:
            assert reply.json()['liveDispatch'] is False
@contextmanager
def opened(browser,width=1280):
    record={}
    with session(app,home,browser,width,record,out,watcher=Watch) as w:
        try:
            yield w
        finally:
            emit('network',posts=w.actions,failures=w.failures)
    emit('session',**record)
def save(w,i):
    p=w.page
    button(p,'记一件事').click()
    p.locator('textarea:visible').fill(phrases[i])
    w.path=API+'deliberations'
    with p.expect_response('**'+w.path) as posted:
        button(p,'仅讨论').click()
    assert posted.value.ok and posted.value.json()['actionAllowed']==False
    expect(p.locator('.discussion')).to_contain_text(phrases[i])
    button(p,'返回工作台').click()
    expect(p.locator('.wish-row').filter(has_text=phrases[i])).to_be_visible()
    emit('save',phrase=phrases[i])
def source(i):
    return ('ZM16 QA '+cases[i][0]+'\n'+['海棠甲','白玉兰乙','','海棠丁'][cases[i][1]]+'\n').encode()
def project(key):
    path,=(home/'.local/share/zhan').glob('zhan-projects-*/'+key+'/project')
    assert path.resolve()==path and path.is_relative_to(home)
    return path
def issue(w,i):
    assert not (out/f"p{i}.json").exists()
    p=w.page
    name,j=cases[i]
    wish=phrases[j]
    src=home/('sample'+str(i))
    src.mkdir(exist_ok=True)
    (src/'flower.txt').write_bytes(source(i))
    button(p,'工程项目').click()
    button(p,'新建工程').click()
    button(p,'普通受托工程').click() if button(p,'普通受托工程').count() else None
    p.get_by_label('项目名称',exact=True).fill(name)
    p.get_by_label('选择源码目录',exact=True).set_input_files(src)
    for role,label in (('engineer','工程作者公开身份'), ('reviewer','独审员公开身份')):
        key=Path(cli('identity','--role',role,'--member','qa-supplement-'+role,'--family','qa-local-'+role,'--home',home/('supplement-'+role))['public'])
        assert key.resolve().is_relative_to(home) and key.name=='public.json'
        p.get_by_label(label,exact=True).set_input_files(key)
    w.allow.append('preview')
    with p.expect_response('**'+SHELF+'/preview') as checked:
        button(p,'核对授权范围').click()
    data=checked.value.json()
    assert data['orders']==data['remaining']==1 and data['title']==name and data['files'][0]['sha256']==sha(source(i))
    assert all(data[role]['member']=='qa-supplement-'+role for role in ('engineer','reviewer'))
    w.change(CREATE,'create')
    root=project(data['id'])
    with p.expect_response('**'+API+'personal-intake') as listing:
        button(p,'从个人空间选择').click()
    item,=[x for x in listing.value.json()['items'] if x['title']==wish]
    path=API+'personal-intake/'+item['ref']
    with p.expect_response('**'+path) as selected:
        p.get_by_role('dialog',name='从个人空间选择').get_by_role('button',name=re.compile(re.escape(wish))).click()
    info=selected.value.json()
    assert info['text']==wish and info['remaining']==1
    w.allow.append(item['ref'])
    with p.expect_response('**'+path,timeout=120000) as sent:
        button(p,'交办这句话').click()
    assert sent.value.ok and sent.value.request.post_data_json=={'preview':info['preview']}
    gid=sent.value.json()['id']
    assert re.fullmatch(r'g-[0-9a-f]{10}',gid)
    row=dict(name=name,wish=wish,id=data['id'],goal=gid,source=sha(source(i)),reviewer=data['reviewer'])
    with (out/f'p{i}.json').open('x') as f:json.dump(row,f,ensure_ascii=False)
    emit("issued",goal=gid,name=name,phrase=wish,source=sha(source(i)))
    expect(button(p,'返回工作台')).to_be_visible(timeout=90000)
    emit('queued',goal=gid,ledger=ledger(root))
def directory(w):
    p=w.page
    if not p.get_by_role('searchbox').count() and button(p,'查看全部想法').count():button(p,'查看全部想法').click()
    expect(p.get_by_role('searchbox')).to_be_visible()
    expect(p.get_by_text('正在核对交办记录…',exact=True)).to_have_count(0,timeout=45000)
    return p.get_by_role('searchbox')
def initial(browser,stage):
    with opened(browser) as w:
        p=w.page
        if stage=='save':
            for j in (3,4):save(w,j)
            box=directory(w)
            box.fill('海棠')
            expect(p.locator('.wish-row')).to_have_count(3)
            expect(p.locator('.wish-row').filter(has_text='甲')).to_contain_text('已签收',timeout=30000)
            observe(w,'preAll')
            button(p,'只看待核对回件').click()
            expect(p.get_by_role('search').get_by_role('status')).to_contain_text('没有匹配的待核对回件',timeout=30000)
            expect(p.locator('.wish-row')).to_have_count(0)
            observe(w,'preOnly')
        else:issue(w,int(stage))
if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path='/usr/bin/chromium',env=env,args=['--disable-background-networking'])
        emit('start',revision=rev,manifest=sha(manifest.read_bytes()),chromium=browser.version,script=sha(Path(__file__).read_bytes()))
        try:
            for action in sys.argv[2:]:initial(browser,action)
        finally:browser.close()
