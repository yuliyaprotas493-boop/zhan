import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from prep import *

ON='只看待核对回件'
OFF='取消'+ON
find='海棠'
a,d,e=phrases[0],phrases[3],phrases[4]
def record(i):
    row=json.loads(((Q.parent/'candidate' if i<3 else out)/f'p{i}.json').read_bytes())
    assert (row['name'],row['wish'])==(cases[i][0],phrases[cases[i][1]])
    root=project(row['id'])
    assert root.resolve().is_relative_to(home) and row['source']==sha((root/'samples/flower.txt').read_bytes())
    return row,root
def audit():
    result=[]
    for i in range(5):
        row,root=record(i)
        folder=root/'work/goals'/row['goal']
        assert list((root/'work/goals').glob('g-*'))==[folder]
        stats=ledger(root)
        assert stats==dict(development_orders=1,development_returns=int(i==1),development_reuse=0)
        assert (folder/'acceptance.json').exists()==(i==0)
        hashes={n:sha((folder/n).read_bytes()) for n in ('mandate.json','order-1.json','decision-1.json','trial-1.json','verification-report.json','acceptance.json') if (folder/n).exists()}
        assert 'order-1.json' in hashes
        assert ('verification-report.json' in hashes)==(i<4)
        result.append(dict(name=row['name'],wish=row['wish'],goal=row['goal'],stats=stats,source=row['source'],hashes=hashes))
    return result
def data(w,label):
    reply=w.snapshot[-1]
    assert reply.ok
    snapshot=reply.json()
    emit('service',stage=label,blocked=snapshot['blocked'],projects=[dict(name=t['title'],phase=t['phase'],changed=t['changed'],progress=t.get('progress',{}).get('step')) for t in snapshot['items']])
    return snapshot
def row(p,phrase):
    return p.locator('.wish-row').filter(has_text=phrase)
def box(p):return p.get_by_role('searchbox')
def status(p):return p.get_by_role('search').get_by_role('status')
def only(w,label,n,partial=False,snap=True):
    p=w.page
    expect(button(p,OFF)).to_have_attribute('aria-pressed','true')
    msg=('仅在已核对的工程中' if partial else '')+'找到 '+str(n)+' 条有回件的想法' if n or partial else ('没有匹配的待核对回件' if box(p).input_value().strip() else '当前可见的想法中没有待核对的回件')
    expect(status(p)).to_have_text(re.compile('^'+re.escape(msg)),timeout=35000)
    expect(p.locator('.wish-row')).to_have_count(n)
    if n:
        expect(row(p,a)).to_contain_text(READY)
        expect(row(p,a)).to_contain_text('补测甲三')
    assert ('暂时无法核对' in p.locator('body').inner_text())==partial
    emit('assert',stage=label,query=box(p).input_value(),count=n,partial=partial)
    if snap:observe(w,label)
def mixed(w):
    p=w.page
    box(p).fill(find)
    expect(row(p,a)).to_contain_text(READY,timeout=30000)
    expect(row(p,d)).to_contain_text('等待工程作者交回',timeout=30000)
    expect(row(p,e)).to_be_visible()
    expect(p.locator('.wish-row')).to_have_count(3)
    observe(w,'withWaiting')
    raw=data(w,'withWaiting')
    assert not raw['blocked'] and len(raw['items'])==4
    assert sorted(t['phase'] for t in raw['items'])==['accepted','recorded','returned','sentBack']
    button(p,ON).click()
    only(w,'mixedOnly',1)
    row(p,a).press('Enter')
    discussion=p.locator('.discussion')
    for title in ['独验甲一','独验甲二','补测甲三']:
        region=discussion.get_by_role('region',name=title,exact=True)
        expect(button(region,'核对原工程')).to_be_visible(timeout=35000)
    emit('relations',sections=discussion.locator('section[aria-label]').all_inner_texts())
    observe(w,'threeOriginals')
    button(p,'返回工作台').click()
    only(w,'discussionBack',1)
    assert box(p).input_value()==find
def trace(w):
    p=w.page
    p.evaluate("""() => {
      window.qFrames=[];
      let prev='';
      window.qObserver=new MutationObserver(()=>{
        const root=document.querySelector('[role=search]');
        if(!root || document.querySelector('[role=dialog]'))return;
        const info={
          term: root.querySelector('input').value,
          on: root.querySelector('button[aria-pressed]')?.getAttribute('aria-pressed')==='true',
          status: root.querySelector('[role=status]').innerText,
          checking:document.body.innerText.includes('正在核对交办记录'),
          rows:[...document.querySelectorAll('.wish-row .card-compact-title')].map(t=>t.innerText),
        };
        if(prev!==JSON.stringify(info)){prev=JSON.stringify(info);window.qFrames.push({...info,ms:Math.round(performance.now())})}
      });
      window.qObserver.observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['aria-pressed']});
    }""")
def rapid(w):
    p=w.page
    box(p).fill(find)
    button(p,ON).click()
    only(w,'rapidInitial',1,snap=False)
    times={}
    def begin(r):
        if urlsplit(r.url).path==SHELF+'/follow-ups': times[r]=time.monotonic()
    def end(r):
        if r.request in times:emit('latency',ms=int((time.monotonic()-times.pop(r.request))*1000),status=r.status)
    p.on('request',begin);p.on('response',end)
    trace(w)
    cdp=p.context.new_cdp_session(p)
    cdp.send('Network.enable')
    def slow(ms):cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=ms,downloadThroughput=-1,uploadThroughput=-1))
    try:
        slow(1150)
        with p.expect_request(lambda r:urlsplit(r.url).path==SHELF+'/follow-ups',timeout=30000):
            box(p).fill('海棠甲')
        box(p).fill('海棠丁')
        only(w,'onlyWaiting',0)
        data(w,'onlyWaiting')
        for term in ('海棠甲','海棠丁','海棠戊','花期','海棠'):
            box(p).fill(term)
            p.wait_for_timeout(165)
        button(p,OFF).click()
        box(p).fill('海棠戊')
        expect(row(p,e)).to_be_visible()
        button(p,ON).click()
        only(w,'onlyUnassigned',0)
        box(p).fill('海棠')
        button(p,OFF).press('Space')
        button(p,ON).press('Enter')
        only(w,'lastTerm',1)
        p.wait_for_timeout(1600)
        only(w,'afterSlowReplies',1,snap=False)
    finally:
        slow(0);cdp.detach()
        frames=p.evaluate('() => {window.qObserver.disconnect();return window.qFrames;}')
        emit('transitions',frames=frames)
    for frame in frames:
        if frame['on']:
            assert all(t==a and frame['term'] in a for t in frame['rows']),frame
            if frame['checking']:assert not frame['rows'] and not frame['status'],frame
    assert w.actions==['launch']
def switches(w):
    p=w.page
    box(p).fill('海棠丁')
    button(p,ON).click()
    only(w,'waitingBeforeLeave',0)
    button(p,'打开快捷轮盘').click()
    button(p,'任务').click()
    expect(p.get_by_text('最近的想法',exact=True)).to_be_visible()
    expect(row(p,d)).to_contain_text('等待工程作者交回',timeout=30000)
    assert not p.get_by_role('searchbox').count() and not button(p,ON).count() and not button(p,OFF).count()
    observe(w,'recentLeaving')
    button(p,'查看全部想法').click()
    directory(w)
    expect(button(p,ON)).to_be_visible()
    assert not box(p).input_value()
    expect(row(p,a)).to_contain_text(READY,timeout=30000)
    expect(p.locator('.wish-row')).to_have_count(5)
    observe(w,'fromRecent')
    box(p).fill(find);button(p,ON).click()
    only(w,'beforeOther',1,snap=False)
    button(p,'打开快捷轮盘').click()
    button(p,'成果').click()
    expect(button(p,'回到全部想法')).to_be_visible()
    assert not p.get_by_role('searchbox').count()
    observe(w,'otherView')
    button(p,'回到全部想法').click()
    expect(button(p,ON)).to_be_visible()
    expect(box(p)).to_have_value('')
    expect(p.locator('.wish-row')).to_have_count(5)
    expect(row(p,a)).to_contain_text(READY,timeout=30000)
    observe(w,'fromOther')
    box(p).fill('海棠丁')
    button(p,ON).click()
    only(w,'beforeCold',0)
    assert w.actions==['launch']
def cold(w):
    p=w.page
    expect(button(p,ON)).to_be_visible()
    expect(box(p)).to_have_value('')
    expect(p.locator('.wish-row')).to_have_count(5)
    expect(row(p,a)).to_contain_text(READY,timeout=30000)
    observe(w,'afterCold')
    button(p,ON).click()
    only(w,'afterColdOnly',1)
def run(ops):
    before=audit()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path='/usr/bin/chromium',env=env,args=['--disable-background-networking'])
        emit('probe',revision=rev,ops=ops,browser=browser.version,script=sha(Path(__file__).read_bytes()),before=before)
        try:
            for action in ops:
                with opened(browser,390 if action in ['switches','cold'] else 1280) as w:
                    directory(w)
                    globals()[action](w)
                    assert not w.reads and all(op in ('launch','events') for op in w.actions)
                assert audit()==before
                emit('unchanged',action=action,after=audit())
        finally:browser.close()
def toggle(w,topic,phrase,verb):
    p=w.page
    row(p,phrase).press('Enter')
    discussion=p.locator('.discussion')
    expect(discussion).to_contain_text(a)
    if verb=='恢复列表预览':p.once('dialog',lambda d:d.accept() if d.type=='confirm' and '确定恢复预览吗' in d.message else d.dismiss())
    w.path=API+'deliberations/'+topic+'/events'
    with p.expect_response('**'+w.path) as changed:
        button(discussion,verb).click()
    assert changed.value.ok
    emit('explicit-edit',stage=verb)
    button(p,'返回工作台').click()
    expect(box(p)).to_be_visible()
def visibility(w):
    p=w.page
    box(p).fill(find)
    expect(row(p,a)).to_contain_text(READY,timeout=30000)
    service=data(w,'prior')
    topic,={i['topicId'] for i in service['items'] if i['title']=='补测甲三'}
    button(p,ON).click()
    only(w,'visibleInitial',1,snap=False)
    for verb,name,restore in [('暂时放下','pausedQuery','继续考虑'),('隐藏列表预览','hiddenQuery','恢复列表预览')]:
        toggle(w,topic,a,verb)
        expect(box(p)).to_have_value(find)
        only(w,name,0)
        view=data(w,name)
        assert [r['title'] for r in view['items']]==['补测丁等待']
        button(p,OFF).click()
        expect(row(p,d)).to_contain_text('等待工程作者交回',timeout=30000)
        expect(row(p,e)).to_be_visible()
        observe(w,name+'All')
        if name=='hiddenQuery':
            assert '海棠甲' not in p.locator('body').inner_text()
            button(p,'清除搜索').click()
            expect(row(p,'已隐藏的想法')).to_be_visible()
            toggle(w,topic,'已隐藏的想法',restore)
            box(p).fill(find)
        else:
            expect(row(p,a)).to_be_visible()
            toggle(w,topic,a,restore)
        expect(box(p)).to_have_value(find)
        button(p,ON).click()
        only(w,name+'Restored',1)
        assert len(data(w,name+'Restored')['items'])==4
    assert w.actions==['launch','events','events','events','events']
def partial(w):
    p=w.page
    box(p).fill(find)
    button(p,ON).click()
    only(w,'priorPartial',1,snap=False)
    for i,label,number in [(0,'acceptedOffline',1),(3,'returnedOffline',0)]:
        path=record(i)[1]/'work/goals'
        assert path.resolve()==path and path.is_relative_to(home)
        mode=path.stat().st_mode&0o777
        try:
            path.chmod(0)
            box(p).fill('海棠甲')
            only(w,label,number,partial=True)
            snap=data(w,label)
            assert snap['blocked']==1 and not any(t['title']==cases[i][0] for t in snap['items'])
            box(p).fill(find)
            only(w,label+'Shared',number,partial=True)
            if i==3:
                button(p,OFF).click()
                expect(row(p,a)).to_contain_text('已签收')
                expect(row(p,a)).to_contain_text('原单已退回')
                expect(row(p,d)).to_contain_text('等待工程作者交回')
                assert READY not in row(p,a).inner_text()
                observe(w,'returnedOfflineAll')
                button(p,ON).click()
                only(w,'pendingRestoration',0,partial=True,snap=False)
        finally:path.chmod(mode)
        only(w,label+'Back',1)
        assert data(w,label+'Back')['blocked']==0
    assert w.actions==['launch']
if __name__=='__main__':run(sys.argv[2:])
