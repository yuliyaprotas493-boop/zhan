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
out=Q/sys.argv[2]
assert out.parent==Q and out.name.isalnum()
out.mkdir(exist_ok=True)
home=out/'disposableQA'
home.mkdir(exist_ok=True)
assert home.resolve()==home and os.getuid()!=0
env=dict(HOME=str(home),TMPDIR=str(home),PATH=os.defpath,LANG='C.UTF-8')
def sha(buf): return sha256(buf).hexdigest()
def cli(*args):
    res=subprocess.run([sys.executable,'-IB',app,*args],cwd=home,env=env,capture_output=True,timeout=140)
    assert res.returncode==0,args[0]
    return json.loads(res.stdout)
manifest=app.parent/'manifest.json'
rev=cli('check')['revision']
assert rev==json.loads(manifest.read_bytes())['revision']
def emit(label,**values):
    with (out/'records.jsonl').open('a') as dest: print(json.dumps(dict(event=label,**values),ensure_ascii=False),file=dest)
    print(label,flush=True)
phrases=['把“海棠甲”改成“红海棠”','把“白玉兰乙”改成“玉兰花”','想记录花期丙']
cases=[('独验甲一',0),('独验甲二',0),('独验乙一',1)]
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
    return ('ZM16 QA '+cases[i][0]+'\n'+['海棠甲','白玉兰乙'][cases[i][1]]+'\n').encode()
def project(key):
    path,=(home/'.local/share/zhan').glob('zhan-projects-*/'+key+'/project')
    assert path.resolve()==path and path.is_relative_to(home)
    return path
def issue(w,i):
    p=w.page
    name,j=cases[i]
    wish=phrases[j]
    src=home/('sample'+str(i))
    src.mkdir(exist_ok=True)
    (src/'flower.txt').write_bytes(source(i))
    button(p,'工程项目').click()
    button(p,'新建工程').click()
    button(p,'本机文字修订').click()
    p.get_by_label('项目名称',exact=True).fill(name)
    p.get_by_label('选择文本目录',exact=True).set_input_files(src)
    w.allow.extend(['programs','preview'])
    with p.expect_response('**'+SHELF+'/preview') as checked:
        button(p,'核对授权范围').click()
    data=checked.value.json()
    assert data['orders']==data['remaining']==1 and data['title']==name and data['files'][0]['sha256']==sha(source(i))
    assert data['engineer']['family']=='rust-text-edit-v1' and data['reviewer']['family']=='python-text-check-v1'
    w.change(CREATE,'create')
    root=project(data['id'])
    with p.expect_response('**'+API+'personal-intake') as listing:
        button(p,'从个人空间选择').click()
    item,=[x for x in listing.value.json()['items'] if x['title']==wish]
    path=API+'personal-intake/'+item['ref']
    with p.expect_response('**'+path) as selected:
        p.get_by_role('dialog',name='从个人空间选择').get_by_role('button',name=re.compile(re.escape(wish))).click()
    info=selected.value.json()
    assert info['text']==wish and info['remaining']==1 and info['textPlan']['matches']=={'flower.txt':1}
    w.allow.append(item['ref'])
    with p.expect_response('**'+path,timeout=120000) as sent:
        button(p,'交办这句话').click()
    assert sent.value.ok and sent.value.request.post_data_json=={'preview':info['preview']}
    gid=sent.value.json()['id']
    assert re.fullmatch(r'g-[0-9a-f]{10}',gid)
    row=dict(name=name,wish=wish,id=data['id'],goal=gid,source=sha(source(i)),reviewer=data['reviewer'])
    with (out/f'p{i}.json').open('x') as f:json.dump(row,f,ensure_ascii=False)
    emit('issued',**row)
    final(root,gid)
    emit('verified',goal=gid,ledger=ledger(root))
def directory(w):
    p=w.page
    if not p.get_by_role('searchbox').count() and button(p,'查看全部想法').count():button(p,'查看全部想法').click()
    expect(p.get_by_role('searchbox')).to_be_visible()
    expect(p.get_by_text('正在核对交办记录…',exact=True)).to_have_count(0,timeout=45000)
    return p.get_by_role('searchbox')
def main():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path='/usr/bin/chromium',env=env,args=['--disable-background-networking'])
        emit('run',revision=rev,manifest=sha(manifest.read_bytes()),script=sha(Path(__file__).read_bytes()),browser=browser.version)
        try:
            for action in sys.argv[3:]:
                if action.startswith('save'):
                    with opened(browser) as w:
                        for i in action[4:]:save(w,int(i))
                elif action.startswith('issue'):
                    with opened(browser) as w:issue(w,int(action[-1]))
                elif action=='first':
                    with opened(browser) as w:
                        box=directory(w)
                        expect(w.page.locator('.wish-row').filter(has_text=phrases[0])).to_contain_text(READY,timeout=40000)
                        observe(w,'first')
                        follow(w)
                        box.fill('海棠')
                        expect(w.page.locator('.wish-row')).to_have_count(1)
                        expect(card(w.page,0)).to_contain_text(READY,timeout=40000)
                        observe(w,'first-search')
                        assert w.actions==['launch']
                else: exercise(browser,action)
        finally:browser.close()
def readcase(i):
    row=json.loads((out/f'p{i}.json').read_bytes())
    assert row['name']==cases[i][0] and row['source']==sha(source(i)) and row['wish']==phrases[cases[i][1]]
    data=project(row['id'])
    assert (data/'samples/flower.txt').read_bytes()==source(i)
    assert (data.parent/'reference/samples/flower.txt').read_bytes()==source(i)
    assert (home/('sample'+str(i))/'flower.txt').read_bytes()==source(i)
    assert re.fullmatch('g-[0-9a-f]{10}',row['goal'])
    return row,data,data/'work/goals'/row['goal']
def audit():
    report=[]
    for i in range(3):
        row,data,folder=readcase(i)
        stats=ledger(data)
        assert stats['development_orders']==1 and stats['development_reuse']==0
        assert list((data/'work/goals').glob('g-*'))==[folder]
        assert not list((data/'work/private/reuse-requests').glob('*.json'))
        files={f:sha((folder/f).read_bytes()) for f in ('order-1.json','verification-report.json','trial-1.json','decision-1.json','mandate.json')}
        report.append(dict(name=row['name'],goal=row['goal'],accepted=(folder/'acceptance.json').exists(),ledger=stats,files=files))
    return report
def follow(w):
    body=w.snapshot[-1].json()
    items=body['items']
    emit('follow',items=[{k:x[k] for k in ('title','phase','changed','topicId')} for x in items],blocked=body['blocked'])
    return body
def tabs(p,target,keys='Enter'):
    for _ in range(55):
        p.keyboard.press('Tab')
        if target.and_(p.locator(':focus')).count():
            expect(target).to_be_in_viewport()
            p.keyboard.press(keys)
            return
    raise AssertionError('control not in tab order')
def card(p,j):
    return p.locator('.wish-row').filter(has_text=phrases[j])
def matched(p,*indices):
    expect(p.locator('.wish-row')).to_have_count(len(indices),timeout=15000)
    for i in indices:expect(card(p,i)).to_be_visible()
def browse(w,action):
    p=w.page
    box=directory(w)
    expect(card(p,0)).to_contain_text(READY,timeout=50000)
    expect(card(p,1)).to_contain_text(READY,timeout=50000)
    matched(p,0,1,2)
    observe(w,action)
    status=follow(w)
    assert not status['blocked'] and len(status['items'])==3 and all(x['phase']=='returned' for x in status['items'])
    assert len({x['topicId'] for x in status['items']})==2
    for title,j in cases:expect(card(p,j)).to_contain_text(title)
    box.fill('海棠')
    matched(p,0)
    expect(card(p,0)).to_contain_text(READY,timeout=30000)
    observe(w,action+'-search')
    box.fill('不存在的词汇')
    matched(p)
    expect(p.get_by_text(re.compile('没有匹配'))).to_be_visible()
    observe(w,action+'-empty')
    tabs(p,button(p,'清除搜索'))
    expect(box).to_have_value('')
    matched(p,0,1,2)
    assert w.actions==['launch'] and not w.reads
def open_original(w,i,action):
    p=w.page
    row,data,folder=readcase(i)
    name=row['name']
    gid=row['goal']
    choice=card(p,cases[i][1])
    expect(choice).to_contain_text(READY,timeout=60000)
    if p.viewport_size['width']<800:
        choice.tap()
        button(p,'查看讨论').tap()
    else:
        tabs(p,choice)
    section=p.locator('.discussion')
    expect(section).to_contain_text(row['wish'])
    entry=section.get_by_role('region',name=name,exact=True)
    expect(entry.get_by_role('status')).to_have_text(READY,timeout=60000)
    if i<2:
        for title,_ in cases[:2]:
            expect(section.get_by_role('region',name=title,exact=True)).to_be_visible()
    observe(w,action+'-discussion')
    with p.expect_response('**'+SHELF+'/'+row['id'],timeout=120000) as preview:
        button(entry,'核对原工程').click()
    current=preview.value.json()
    assert current['remaining']==0 and current['orders']==1 and current['reviewer']==row['reviewer']
    assert current['files'][0]['sha256']==row['source']
    expect(button(p,'打开原单')).to_be_visible()
    observe(w,action+'-preview')
    assert w.actions==['launch']
    old=w.origin
    with p.expect_response(lambda r:r.url.endswith(API+'workspaces') and urlsplit(r.url).netloc!=old and r.ok,timeout=180000) as listing:
        with p.expect_response('**'+API+'workspaces/'+gid,timeout=180000) as detail:
            post=w.change('打开原单','reopen')
    assert post['id']==row['id'] and post['preview']==current['preview']
    view=listing.value.json()
    assert view['projectShelf']['focusGoal']==detail.value.json()['id']==gid
    assert view['development']['calls']==0 and view['development']['localText'] is True
    task=p.get_by_role('dialog',name='详情',exact=True)
    expect(task).to_contain_text(row['wish'])
    expect(button(task,'签收本次交付')).to_be_visible(timeout=60000)
    assert w.actions==['launch','reopen','launch']
    observe(w,action+'-original')
    emit('original',goal=gid,focusGoal=view['projectShelf']['focusGoal'],text=row['wish'],name=name,remaining=current['remaining'],calls=view['development']['calls'])
def partial(w,action):
    p=w.page
    box=directory(w)
    expect(p.get_by_role('alert').filter(has_text='暂时无法核对').first).to_be_visible(timeout=30000)
    response=follow(w)
    assert response['blocked']==1 and len(response['items'])==2 and {x['title'] for x in response['items']}=={n for n,j in cases[:2]}
    observe(w,action)
    box.fill('玉兰')
    expect(card(p,1)).to_be_visible()
    expect(p.get_by_role('alert').filter(has_text='暂时无法核对').first).to_be_visible(timeout=30000)
    observe(w,action+'-unknown')
    button(p,'清除搜索').click()
    assert w.actions==['launch']
def exercise(browser,action):
    before=audit()
    emit(action+'-before',projects=before)
    width=390 if 'mobile' in action else 1280
    if action.startswith('partial'):
        path=readcase(2)[1]/'work/goals'
        assert path.resolve()==path and path.is_relative_to(home)
        mode=path.stat().st_mode&0o777
        with opened(browser,width) as w:
            try:
                path.chmod(0)
                partial(w,action)
            finally:path.chmod(mode)
            expect(card(w.page,1)).to_contain_text(READY,timeout=55000)
            assert follow(w)['blocked']==0
            observe(w,action+'-restored')
    else:
        with opened(browser,width) as w:
            if action.startswith('browse'):browse(w,action)
            elif action.startswith('open'):
                box=directory(w)
                box.fill('海棠' if int(action[-1])<2 else '玉兰')
                open_original(w,int(action[-1]),action)
            else:raise ValueError(action)
    after=audit()
    assert before==after
    emit(action+'-after',projects=after)
if __name__=='__main__':main()
