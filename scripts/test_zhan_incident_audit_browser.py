"""Usage: python -IB scripts/test_zhan_incident_audit_browser.py DIST_STAGE_E_GENUI NEW_OUTPUT
Uses the checkout backend, a temporary personal space, and local Chromium. No model."""
from pathlib import Path
import json,os,sys,tempfile
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
here=Path(__file__).resolve().parent
sys.path[:0]=[str(here),str(here.parent/'backend')]
from test_zhan_organization_browser import Controls
from stage_e import server,personal_space,project_server
from stage_e.browser_launch import Launch
from stage_e.test_dialogue_incidents import reserve, PRIVATE
from playwright.sync_api import sync_playwright,expect

def exercise(ui, expected_event, link):
    responses=[]
    def endpoint(response):
        return response.url.endswith('/dialogue/audit')
    def observe(response):
        if endpoint(response):
            responses.append(response)
    ui.p.on('response',observe)
    p=ui.p
    p.set_default_timeout(45000)
    ui.start(link)
    expected=4 if ui.fresh else 3
    ui.btn('待你决定 · '+str(expected)).wait_for()
    ui.tap('待你决定 · '+str(expected))
    panel=p.get_by_role('region',name='回复中断记录')
    expect(panel.locator('.ri-line')).to_have_count(expected,timeout=25000)
    ui.shot('list')
    if ui.fresh:
        job=panel.locator('.ri-line').filter(has_text='结果未知').first
        job.locator(":scope > summary").click()
        job.locator(".ri-controls select").select_option('checked')
        ui.btn('确认并移入历史',job).scroll_into_view_if_needed()
        ui.shot('confirm')
        ui.tap('确认并移入历史',job)
        expect(panel.locator('.ri-line')).to_have_count(3,timeout=25000)
    with p.expect_response(lambda r:r.url.endswith('/dialogue/incidents') and
                           r.request.post_data_json.get('history')) as history:
        ui.tap('处理历史（1）',panel)
    original,=history.value.json()['rows']
    assert original['decision']=='checked' and original['turn']==1
    expect(panel.locator('.ri-line')).to_have_count(1)
    panel.locator('.ri-line > summary').click()
    expect(panel).to_contain_text('我标记为「本人已查明」')
    expect(panel).to_contain_text('结果未知')
    ui.shot('history')
    ui.tap('回第 1 轮核对',panel)
    expect(ui.log).to_contain_text('此处不是可展示的历史对话')
    ui.tap('脉络')
    p.get_by_text('负责人、待办与中断回复',exact=True).click()
    trace=p.locator('details.reply-incidents[open]')
    expect(trace).to_contain_text('拟请负责人处理 1 项')
    expect(trace).to_contain_text('本轮未完成')
    ui.btn('查看话题待办',trace).scroll_into_view_if_needed()
    ui.shot('trace')
    p.locator('.room-trace .org-forward').filter(has_text='活动与用量').click()
    audit=p.locator('.room-activity .member-audit')
    audit.locator('summary').first.click()
    expect(audit.locator('.ma-event').first).to_be_visible(timeout=20000)
    with p.expect_response(lambda r:endpoint(r) and r.request.post_data_json.get('kind')=='incident') as result:
        audit.get_by_label('审计类型').select_option('incident')
    event,=result.value.json()['rows']
    assert event['kind']=='incident' and event['by']=='owner' and event['source']=='journal'
    assert event['cursor']==[original['at'],13,original['n']]
    assert all(event[k]==original[k] for k in ('room','actor','turn'))
    assert event['title']=='处置中断回复' and event['detail']=='本人已查明。'
    if not ui.fresh:
        assert event==expected_event
    item=audit.locator('.ma-event')
    expect(item).to_have_count(1)
    item.locator('summary').click()
    expect(item).to_contain_text('本人已查明。')
    assert PRIVATE not in audit.text_content()
    assert len(responses)>=2 and all(r.ok and PRIVATE not in str(r.json()) for r in responses)
    ui.btn('回到第 1 轮',item).scroll_into_view_if_needed()
    ui.shot('audit')
    ui.tap('回到第 1 轮',item)
    expect(audit).not_to_be_visible()
    expect(ui.log).to_be_visible()
    expect(ui.log).to_contain_text(PRIVATE)
    ui.shot('return')
    ui.tap('脉络')
    p.get_by_text('负责人、待办与中断回复',exact=True).click()
    ui.tap('查看话题待办',trace)
    expect(ui.dialog).to_contain_text('核对售后单')
    ui.shot('todo')
    p.reload(wait_until='domcontentloaded')
    ui.tap('BOT')
    ui.tap('Muse的档案')
    profile=p.get_by_role('region',name='成员档案')
    profile.get_by_text('负责的群与中断回复',exact=True).click()
    expect(profile).to_contain_text('拟请负责人处理 1 项')
    ui.btn('查看话题待办',profile).scroll_into_view_if_needed()
    ui.shot('profile')
    assert not ui.row['blocked'] and not ui.row['errors'], ui.row
    assert ui.usage()['used']==2 and ui.usage()['reserved']==0

    assert 'dialogue' not in ui.row['posts']
    assert ui.row['maxOverflow']==0
    ui.row.update(noMessageInAudit=True, originalTurn=event['turn'],
                  matchedRestart=not ui.fresh, usage=2, reserved=0)
    return event

def main():
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    base=Path(sys.argv[2]).resolve()
    base.mkdir(mode=0o700)

    server.STATIC=Path(sys.argv[1]).resolve(strict=True)
    project_server.STATIC=server.STATIC
    assert (server.STATIC/'stage-e-genui.html').is_file()

    expected_event=None
    with tempfile.TemporaryDirectory(dir=base) as folder,sync_playwright() as pw:
        env=dict(PATH=os.defpath,HOME=folder,TMPDIR=folder,LANG='C.UTF-8',XDG_DATA_HOME=folder+'/user')
        home=Path(folder)/"space"
        home.mkdir(mode=0o700)
        with pw.chromium.launch(executable_path='/usr/bin/chromium',env=env,args=['--disable-background-networking']) as browser:
            for width,fresh in [(360,True),(1280,False)]:
                host=personal_space.open_space(home,create=fresh)
                # Run the real project server on its ephemeral port. Only the
                # foreground loop moves to a thread so we can drive Chromium.
                def serve(srv):
                    nonlocal expected_event
                    srv.local_launch=Launch(srv.server_port,host)
                    s=host.dialogue
                    s.start()
                    if fresh:
                        for idx,mode in enumerate(('brief','relay')):
                            req=reserve(s,mode,("售后复核","分批处理")[idx])
                            assert s._take()
                            s.handle("stop",{"requestId":req["requestId"]})
                            s.handle("board",dict(room=req["room"],revision=1,boardVersion=0,requestId=str(uuid4()),
                                     change=dict(type="todo",text="核对售后单",person=req["people"][0],source=None)))
                    runner=Thread(target=run,args=(srv,),daemon=True)
                    runner.start()
                    origin='http://127.0.0.1:'+str(srv.server_port)
                    dest=base/str(width)
                    dest.mkdir(exist_ok=True)
                    row=dict(width=width,phase="fresh" if fresh else "restart",errors=[],blocked=[],posts=[],shots=[])
                    with browser.new_context(service_workers='block', locale='zh-CN', timezone_id='Asia/Shanghai',
                      viewport=dict(width=width,height=740 if fresh else 900),is_mobile=fresh,has_touch=fresh) as ctx:
                        ui=Controls(ctx,origin,home,dest,row,'members')
                        ui.allowed.discard('dialogue')
                        ui.allowed.update(('dialogue/board','dialogue/audit'))
                        try:
                            expected_event=exercise(ui,expected_event,srv.local_launch.link())
                            print('passed',width,json.dumps(row,ensure_ascii=False))
                        except Exception as e:
                            print('failure',type(e).__name__,str(e).splitlines()[0][:140],row)
                            if ui.p.locator('.mv9-app').count():
                                ui.shot('failure')
                            raise
                        finally:
                            srv.shutdown()
                            runner.join()
                run=project_server.QuietServer.serve_forever
                with patch.object(project_server.QuietServer,'serve_forever',serve):
                    project_server.serve_workspace(host,home/'desk',0)

if __name__ == '__main__':
    main()
