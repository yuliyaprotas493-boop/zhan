"""Real Chromium checks for local viewing, device transfers and authorized imports."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile

from playwright.sync_api import expect


@contextmanager
def another(ui):
    from test_zhan_organization_browser import launch,Controls
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp)
        env=dict(PATH=os.defpath,LANG="C.UTF-8",HOME=tmp,TMPDIR=tmp,XDG_DATA_HOME=str(home/"data"))
        row=dict(phase="peer",width=1280,errors=[],blocked=[],posts=[],shots=[])
        folder=ui.dest.parent/"peer"
        folder.mkdir()
        ui.row["peer"]=row
        with launch(ui.app,home,env,None,row) as url:
            ctx=ui.ctx.browser.new_context(service_workers="block",locale="zh-CN",timezone_id="Asia/Shanghai",
                                           viewport=dict(width=1280,height=880))
            try:
                peer=Controls(ctx,url,home,folder,row,"pair")
                assert peer.origin!=ui.origin
                peer.start(url)
                yield peer
                peer.finish(False)
                assert not row["errors"] and not row["blocked"]
            finally:
                ctx.close()


def pair(ui):
    """Separate browser profiles, cookies, server ports, databases and launch handoffs."""
    def prepare(owner,raw):
        page=owner.p
        page.get_by_label("选择互传文件").set_input_files(dict(
            name="材料清单.txt",mimeType="text/plain",buffer=raw))
        owner.tap("发给配对设备")

    def receive(owner,raw):
        owner.tap("接收并校验")
        link=owner.p.get_by_role("link",name="下载原件")
        expect(link).to_be_visible(timeout=35000)
        with owner.p.expect_download() as saved:
            link.click()
        assert saved.value.path().read_bytes()==raw
        owner.row["deliveredFile"]=dict(bytes=len(raw),digest=sha256(raw).hexdigest())

    with another(ui) as peer:
        a,b=ui.p,peer.p
        ui.menu("设备互传")
        peer.menu("设备互传")
        ui.tap("发起配对")
        invitation=a.get_by_label("本机邀请")
        expect(invitation).to_be_visible(timeout=26000)
        peer.tap("我收到了邀请")
        b.get_by_label("对方的邀请").fill(invitation.input_value())
        peer.tap("生成回应")
        response=b.get_by_label("本机回应")
        expect(response).to_be_visible(timeout=26000)
        a.get_by_label("对方的回应").fill(response.input_value())
        ui.tap("连接对方")
        for p in (a,b):
            expect(p.locator(".dt-match")).to_be_visible(timeout=40000)
            expect(p.get_by_label("选择互传文件")).to_have_count(0)
        assert a.locator(".dt-match").inner_text()==b.locator(".dt-match").inner_text()
        ui.tap("两边一致，确认配对")
        expect(a.get_by_label("选择互传文件")).to_have_count(0)
        peer.tap("两边一致，确认配对")
        for p in (a,b):
            expect(p.locator(".dt-ready")).to_be_visible(timeout=20000)
        ui.row["consented"]=True
        raw=("书房现场材料核对，逐份保留换行。\r\n"*1600+"最后一页。").encode()
        assert 4*16384<len(raw)<256*1024
        prepare(ui,raw)
        peer.tap("拒绝接收")
        expect(a.locator(".device-transfer")).to_contain_text("对方未接收",timeout=12000)
        expect(b.get_by_role("link",name="下载原件")).to_have_count(0)
        ui.row["declined"]=True
        prepare(ui,raw)
        receive(peer,raw)
        expect(a.locator(".device-transfer")).to_contain_text("对方已确认收到",timeout=20000)
        peer.shot("received")
        reverse="清单核对完成，有一处需要再确认。".encode()
        prepare(peer,reverse)
        receive(ui,reverse)
        ui.shot("two-way")
        peer.tap("断开并清空")
        for p in (a,b):
            expect(p.get_by_role("button",name="发起配对",exact=True)).to_be_visible(timeout=20000)
            expect(p.get_by_role("link",name="下载原件")).to_have_count(0)
            expect(p.locator(".dt-ready")).to_have_count(0)
        ui.row["disconnected"]=True
        ui.shot("cleared")


def web(ui):
    ui.menu("浏览网页")
    p=ui.p
    area=p.get_by_role("region",name="受限浏览器")
    source="""<!doctype html><html lang="zh-CN"><title>书房开放日</title>
      <body><h1>社区书房</h1><p>周六上午十点开放。</p>
      <a href="#attend">查看报名</a>
      <table><tr><th>分类</th><th>数量</th></tr><tr><td>儿童读物</td><td>26 册</td></tr></table>
      <ul><li>抵达后签到</li><li>归还图书</li></ul>
      <h2 id="attend">报名方式</h2><p>现场登记</p>
      <img src="https://example.invalid/cover.png">
      <form><input type="button" value="远程报名"></form>
      <script>document.title='未授权执行';</script></body></html>"""
    area.locator('input[type="file"]').first.set_input_files(dict(
        name="书房开放日.html",mimeType="text/html",buffer=source.encode()))
    pane=area.locator(".wv-content").first
    expect(pane).to_contain_text("周六上午十点开放",timeout=20000)
    expect(pane).to_contain_text("儿童读物")
    expect(pane.locator("script,img,form,iframe,input")).to_have_count(0)
    expect(area.locator(".wv-tabs button").first).to_contain_text("书房开放日")
    area.get_by_label("查找本页文字").fill("读物")
    ui.tap("查找下一处",area)
    ui.shot("view")
    ui.tap("本人操作 60 秒",area)
    expect(ui.btn("立即撤回",area)).to_be_visible()
    ui.shot("owner")
    ui.tap("新建浏览器标签",area)
    ui.tap("关闭第 2 个标签",area)
    expect(ui.btn("本人操作 60 秒",area)).to_be_visible()
    ui.tap("本人操作 60 秒",area)
    ui.tap("立即撤回",area)
    expect(ui.btn("立即撤回",area)).to_have_count(0)
    assert not ui.row["blocked"]
    ui.tap("关闭第 1 个标签",area)
    expect(area).not_to_contain_text("儿童读物")
    ui.row.update(imported=True,externalRequests=len(ui.row["blocked"]),withdrawn=True)
    ui.shot("cleared")


def intake(ui):
    def open_panel():
        ui.tap("菜单与对话")
        ui.aside.get_by_role("searchbox",name="搜索工作台").fill("外部工单")
        ui.aside.locator("[data-result]").filter(has_text="外部工单").first.click()
        area=ui.p.locator(".external-intake")
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()
        return area

    if ui.fresh:
        ui.start_chat()
        ui.inp.fill("本机接收组")
        ui.tap("存为本机笔记")
        expect(ui.log).to_contain_text("本机接收组",timeout=20000)
        ui.leave()
    area=open_panel()
    note="周末书房该准备多少把椅子？"
    area.locator(".ei-draft > summary").click()
    if ui.fresh:
        area.get_by_label("飞书群名").fill("书房值班")
        area.get_by_label("拟请谁回复").select_option(index=1)
        area.get_by_label("想问什么").fill(note)
        ui.tap("保存草稿",area)
        expect(area.locator(".ei-draft")).to_contain_text("已加密",timeout=15000)
        ui.shot("feishu")
        ui.p.reload(wait_until="commit")
        ui.btn("菜单与对话").wait_for()
        area=open_panel()
        area.locator(".ei-draft > summary").click()
        expect(area.get_by_label("想问什么")).to_have_value(note)
        ui.tap("清除设置与草稿",area)
    expect(area.get_by_label("想问什么")).to_have_value("")
    area.locator(".ei-draft > summary").click()
    chooser=area.get_by_label("选择外部工单或飞书副本")
    chooser.set_input_files(ui.intake/"summary.json")
    expect(area).to_contain_text("#17",timeout=15000)
    dest=area.get_by_label("放到哪个话题")
    dest.select_option(index=1)
    ui.shot("issue")
    ui.tap("填入待办草稿",area)
    if ui.fresh:
        entry=ui.dialog.get_by_role("textbox",name="待办内容")
        expect(entry).to_have_value(re.compile(".*#17.*"),timeout=20000)
        ui.tap("保存待办",ui.dialog)
        expect(entry).to_have_count(0,timeout=15000)
        ui.shot("todo")
    else:
        expect(area).to_contain_text("已有此待办",timeout=20000)
        ui.shot("deduplicated")
    assert ui.api("dialogue")["rooms"][0]["todoCount"]==1
