import sys, tempfile, re
from pathlib import Path
from localui import session, expect

def run(p, folder):
    def button(name):
        return p.get_by_role('button',name=name,exact=True)
    def snap(tag):
        file = folder/(tag+'.png')
        p.screenshot(path=file)
        return file
    print('Chromium',p.context.browser.version,p.viewport_size)
    expect(button('说说我的想法')).to_be_visible()
    changes=[]
    def observe(req):
        if req.method not in ('GET','HEAD','OPTIONS'):
            changes.append((req.method,req.resource_type))
    p.on('request',observe)
    button('打开快捷轮盘').tap()
    button('全局').tap()
    expect(p.get_by_role('heading',name='全局',exact=True)).to_be_visible()
    p.wait_for_timeout(900)
    area=p.get_by_role('main')
    expect(area).to_be_attached()
    snap('global')
    message=area.inner_text().strip()
    print('main',repr(message),'writes',changes)
    assert re.search('没有|暂无|尚无|还没|空|未有|无可|暂时没|尚未|未发现|还无|未产生|暂无|没有|0 ?项',message), '全局正文没有说明当前为空'
    controls=area.locator('button:visible,a:visible,[role=button]:visible,[role=link]:visible')
    targets=controls.filter(has_text=re.compile('任务|回到|返回|回去'))
    if not targets.count():
        targets=area.get_by_role('button',name=re.compile('任务|回到|返回|回去'))
    if not targets.count() and controls.count()==1:
        targets=controls
    assert targets.count(),'全局说明区域未找到可用的返回入口'
    expect(targets.first).to_be_in_viewport()
    targets.first.tap()
    p.wait_for_timeout(500)
    snap('after')
    expect(p.get_by_role('heading',name='任务',exact=True)).to_be_visible()
    expect(button('说说我的想法')).to_be_visible()
    expect(p.get_by_role('banner')).to_contain_text(re.compile(r'0\s*项'))
    assert not changes,changes

if __name__=='__main__':
    output=Path(sys.argv[2]) if len(sys.argv)>2 else Path(tempfile.mkdtemp())
    output.mkdir(exist_ok=True,parents=True)
    assert not any(output.iterdir()),'输出目录非空'
    with session(sys.argv[1]) as page:
        try:
            run(page,output)
        except AssertionError as exc:
            page.screenshot(path=output/'failure.png')
            print('FAIL',exc)
            sys.exit(1)
    print('PASS')
