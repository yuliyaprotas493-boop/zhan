"""Real browser checks for local viewing, device transfers and authorized imports."""
from contextlib import ExitStack, contextmanager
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
        with launch(ui.app,home,env,None,row) as url, ExitStack() as cleanup:
            browser=ui.ctx.browser
            if browser.browser_type.name=="firefox":
                browser=browser.browser_type.launch(env=env)
                cleanup.callback(browser.close)
            ui.row["independentBrowsers"]=browser is not ui.ctx.browser
            ctx=browser.new_context(service_workers="block",locale="zh-CN",timezone_id="Asia/Shanghai",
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


def _excerpt(ui,line=1):
    ui.tap("预览并选取文字")
    preview=ui.p.get_by_role("region",name="文件预览")
    choose=preview.get_by_label(f"选择第 {line} 行",exact=True)
    choose.check()
    ui.tap("带回草稿",preview)
    expect(preview).to_contain_text("已放入草稿，尚未发送。")
    ui.shot("quoted")
    # A second excerpt cannot silently overwrite a draft, even from the same attachment.
    choose.check()
    ui.tap("带回草稿",preview)
    expect(preview).to_contain_text("未放入草稿。")
    ui.tap("收起预览",preview)
    expect(preview).to_have_count(0)
    assert not ui.api("dialogue")["rooms"]


def _verify_excerpt(ui,name,raw,line=1):
    ui.tap("对话")
    digest=sha256(raw).hexdigest()
    text=raw.decode().splitlines()[line-1]
    draft=f"《{name}》第 {line} 行\n> {text}\n\n互传原件 SHA-256　{digest}"
    expect(ui.inp).to_have_value(draft,timeout=18000)
    assert not ui.api("dialogue")["rooms"]
    ui.row.update(excerpt=dict(sha256=digest,line=line,existingDraftPreserved=True,posted=False))
    ui.tap("展开编辑")
    expect(ui.inp).to_have_value(draft)
    ui.shot("excerpt")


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
        def wait_code(p,field,owner):
            try:
                expect(field).to_be_visible(timeout=26000)
            except AssertionError:
                # Never capture an invitation, response, fingerprint or address.
                reason=p.locator(".device-transfer [role=status]").first
                if reason.count():
                    note=reason.inner_text()
                    if re.fullmatch(r"[\u4e00-\u9fff ，。WebRTC、]+",note):
                        owner.row["pairNote"]=note[:90]
                owner.row["phase"]=owner.row["phase"] or "unready"
                raise
        wait_code(a,invitation,ui)
        peer.tap("我收到了邀请")
        b.get_by_label("对方的邀请").fill(invitation.input_value())
        peer.tap("生成回应")
        response=b.get_by_label("本机回应")
        wait_code(b,response,peer)
        # A paste error must not throw away a still valid invitation.
        a.get_by_label("对方的回应").fill("不完整")
        ui.tap("连接对方")
        expect(a.locator(".device-transfer")).to_contain_text("配对资料无效")
        assert invitation.is_visible()
        ui.row["retryResponse"]=True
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
        extra="这份需等上一份保存后才能收。".encode()
        prepare(ui,extra)
        expect(a.locator(".device-transfer")).to_contain_text("请等对方保存并移除上一份副本",timeout=12000)
        expect(b.get_by_role("button",name="接收并校验")).to_have_count(0)
        with b.expect_download() as still:
            b.get_by_role("link",name="下载原件").click()
        assert still.value.path().read_bytes()==raw
        ui.row["preservedPrevious"]=True
        peer.tap("移除副本")
        expect(b.get_by_role("link",name="下载原件")).to_have_count(0)
        prepare(ui,extra)
        receive(peer,extra)
        peer.row["nextFile"]=peer.row.pop("deliveredFile")
        peer.row["deliveredFile"]=dict(bytes=len(raw),digest=sha256(raw).hexdigest())
        reverse="清单核对完成，有一处需要再确认。".encode()
        prepare(peer,reverse)
        receive(ui,reverse)
        ui.shot("two-way")
        _excerpt(ui)
        from zhan_organization_cases_rtc import check_transfer_limits
        check_transfer_limits(ui,peer)
        peer.tap("断开并清空")
        for p in (a,b):
            expect(p.get_by_role("button",name="发起配对",exact=True)).to_be_visible(timeout=20000)
            expect(p.get_by_role("link",name="下载原件")).to_have_count(0)
            expect(p.locator(".dt-ready")).to_have_count(0)
        ui.row["disconnected"]=True
        ui.shot("cleared")
        _verify_excerpt(ui,"材料清单.txt",reverse)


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
    import json
    received=json.loads((ui.intake/"summary.json").read_text()).get("schema")=="zhan.github-received/v1"
    if received:
        expect(area).to_contain_text("仅记录收到的新工单")
        expect(area).to_contain_text("未规划、未派发")
    ui.row["intakeType"]="received" if received else "legacy"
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


def carry(ui):
    """Separate installed sessions, localhost ports and profiles. Manual file handoff only."""
    ui.menu("设备互传")
    ui.tap("不在同一网络？用离线文件互传")
    page=ui.p.get_by_role("region",name="离线互传")
    expect(ui.btn("我要收文件")).to_be_visible()
    expect(page.get_by_role("link")).to_have_count(0)
    assert not ui.api("dialogue")["rooms"]
    if not ui.fresh:
        ui.shot("after-restart")
        return

    def save(owner,label):
        link=owner.p.get_by_role("link",name=label,exact=True)
        expect(link).to_be_visible(timeout=30000)
        with owner.p.expect_download() as item:
            link.click()
        return item.value.suggested_filename,item.value.path().read_bytes()

    def pick(owner,label,name,body):
        owner.p.get_by_label(label,exact=True).set_input_files(dict(
            name=name,mimeType="application/octet-stream",buffer=body))

    name="现场清点清单.md"
    raw=("# 清点材料\r\n"+"装配图、尺寸记录与补充意见\n"*1400).encode()
    digest=sha256(raw).hexdigest()
    with another(ui) as peer:
        peer.menu("设备互传")
        peer.tap("不在同一网络？用离线文件互传")
        ui.tap("我要收文件")
        req,body=save(ui,"保存收件申请")
        assert req.endswith(".zreq") and len(body)<2048
        pick(peer,"导入对方的收件申请",req,body)
        code=ui.p.get_by_label("收件申请编号").inner_text()
        expect(peer.p.get_by_label("收件申请编号")).to_have_text(code)
        pick(peer,"选择要加密的原件",name,raw)
        expect(peer.btn("生成加密文件")).to_be_disabled()
        peer.p.get_by_role("checkbox",name="已和收件人核对编号，同意交出这份原件").check()
        peer.tap("生成加密文件")
        try:
            wrapped,sealed=save(peer,"保存加密文件")
        except AssertionError:
            notice=peer.p.locator(".device-transfer [role=status]")
            if notice.count():
                print("收件申请已核对，发件端提示",notice.first.inner_text()[:110])
            print("发件端操作",peer.p.locator(".device-transfer button").all_text_contents())
            raise
        assert wrapped.endswith(".jwe") and name.encode() not in sealed and raw[:32] not in sealed
        peer.p.locator(".device-transfer summary").filter(has_text="核对文件指纹").first.click()
        expect(peer.p.get_by_role("region",name="离线互传")).to_contain_text(digest)
        peer.shot("packed")
        ui.p.bring_to_front()
        pick(ui,"选择收到的加密文件",wrapped,sealed[:-35])
        ui.tap("接收并核对原件")
        expect(page.get_by_role("status")).to_be_visible()
        expect(ui.btn("接收并核对原件")).to_be_enabled()
        expect(page.get_by_role("link",name="下载已核对的原件")).to_have_count(0)
        pick(ui,"选择收到的加密文件",wrapped,sealed)
        ui.tap("接收并核对原件")
        received,data=save(ui,"下载已核对的原件")
        assert data==raw and received==name
        page.locator("summary").filter(has_text="核对文件指纹").first.click()
        expect(page).to_contain_text(digest)
        expect(page.get_by_label("选择收到的加密文件")).to_have_count(0)
        ui.shot("verified")
        _excerpt(ui,2)
        ui.tap("结束并清空")
        ui.tap("我要收文件")
        expect(page.get_by_role("link",name="保存收件申请")).to_be_visible(timeout=25000)
        pick(ui,"选择收到的加密文件",wrapped,sealed)
        ui.tap("接收并核对原件")
        expect(page).to_contain_text("不属于本次收件申请")
        expect(page.get_by_role("link",name="下载已核对的原件")).to_have_count(0)
        ui.tap("取消收件并清空")
        expect(page.get_by_role("link")).to_have_count(0)
        assert not peer.api("dialogue")["rooms"]
        assert not ui.api("dialogue")["rooms"]
        ui.shot("cleared")
        _verify_excerpt(ui,name,raw,2)
        ui.row.update(bytes=len(raw),digest=digest,emptyBothSides=True,wrongRequestRejected=True,
                      truncatedRejected=True,verifiedOriginal=True,separateServers=True)
