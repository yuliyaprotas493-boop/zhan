"""Acceptance of restored V9 operations against an installed build and private test space."""
from hashlib import sha256
import re
from playwright.sync_api import expect


def members(ui):
    ui.tap("BOT")
    ui.tap("户部的档案")
    profile=ui.p.get_by_role("region",name="成员档案")
    prefs=profile.get_by_role("region",name="成员工作偏好")
    ui.tap("工作偏好与私有笔记",prefs)
    style=prefs.get_by_role("textbox",name="常驻指令")
    identity="先核对固定成本，再列出可调整的支出。"
    private="家庭预算仅供我查阅。"
    if ui.fresh:
        expect(style).to_have_value("")
        for text in (identity,"先提出三条建议。"):
            style.fill(text)
            ui.tap("保存",prefs)
            expect(ui.btn("保存",prefs)).to_have_count(0,timeout=15000)
        prefs.get_by_text("记忆变更记录",exact=True).click()
        prefs.get_by_text(re.compile("^第 1 版.*常驻指令")).click()
        ui.tap("将常驻指令恢复到第 1 版",prefs)
        expect(style).to_have_value(identity,timeout=10000)
        expect(prefs).to_contain_text("我恢复了常驻指令")
        style.scroll_into_view_if_needed()
        ui.shot("member-history")
    expect(style).to_have_value(identity)
    ui.tap("私有业务笔记",prefs)
    note=prefs.get_by_role("textbox",name="私有业务笔记")
    if ui.fresh:
        note.fill(private)
        ui.tap("保存",prefs)
        expect(ui.btn("保存",prefs)).to_have_count(0,timeout=15000)
    expect(note).to_have_value(private)
    ui.tap("工作偏好与私有笔记",prefs)
    routine=profile.get_by_role("region",name="成员例程")
    ui.tap("定时例程",routine)
    if ui.fresh:
        ui.tap("新建例程",routine)
        ui.tap("保存例程",routine)
        ui.tap("启用",routine)
        expect(routine).to_contain_text("下次")
        ui.tap("暂停",routine)
        expect(ui.btn("启用",routine)).to_be_enabled()
        ui.tap("立即运行一次",routine)
    expect(routine).to_contain_text("手动运行")
    expect(routine).to_contain_text("已暂停自动运行。")
    routine.locator("summary").first.scroll_into_view_if_needed()
    ui.shot("routine")
    ui.row.update(preferenceRestored=True,routineRuns=routine.locator("summary").count())
    assert ui.row["routineRuns"]==1
    ui.tap("发消息",ui.aside)
    if ui.fresh:
        ui.tap("查成员职责")
    expect(ui.log).to_contain_text("账本",timeout=15000)
    expect(ui.log).not_to_contain_text(private)


def inboxes(ui):
    title="展会物料校对"
    name="展签清单.txt"
    raw="展签共 12 张\r\n逐一核对版次。\n".encode()
    if ui.fresh:
        ui.start_chat()
        ui.prepare_group(title,"户部","工部")
        ui.tap("进入群聊",ui.dialog)
        ui.tap("对话工具")
        ui.tap("同区文件")
    else:
        ui.tap("进入群聊 "+title)
        expect(ui.log.get_by_text("核对同区文件")).to_have_count(2)
        ui.log.get_by_text("核对同区文件").last.click()
    panel=ui.p.get_by_role("region",name="同区文件")
    rows=panel.locator(".rt-title")
    if ui.fresh:
        field=panel.get_by_label("选择同区文件")
        expect(field).to_be_enabled(timeout=10000)
        field.set_input_files(dict(name=name,mimeType="text/plain",buffer=raw))
        panel.locator("fieldset label").filter(has_text="户部").first.click()
        ui.shot("select-file")
        ui.tap("发送到同区",panel)
        expect(rows).to_have_count(1)
        if rows.first.get_attribute("aria-expanded")!="true":
            rows.first.click()
        expect(panel.locator(".rt-box")).to_have_count(1)
        expect(panel.locator(".rt-box")).to_contain_text("户部")
        ui.tap("同区转交",panel)
        panel.locator("fieldset label").filter(has_text="工部").first.click()
        ui.tap("确认转交",panel)
    expect(rows).to_have_count(2,timeout=12000)
    for i,who in enumerate(("工部","户部")):
        if rows.nth(i).get_attribute("aria-expanded")!="true":
            rows.nth(i).click()
        box=panel.locator(".rt-box")
        expect(box).to_contain_text(who)
        if not ui.fresh:
            expect(box).to_contain_text("本人首次取回并校验")
        with ui.p.expect_download() as receipt:
            ui.tap("取回并下载",box)
        file=receipt.value
        assert file.suggested_filename==name and file.path().read_bytes()==raw
        expect(box).to_contain_text("本人首次取回并校验")
        box.scroll_into_view_if_needed()
        ui.shot("forwarded" if not i else "original")
    ui.row.update(checkedDownloads=2,sha256=sha256(raw).hexdigest())
    state=ui.api("dialogue")
    thread=next(r for r in state["rooms"] if r["title"]==title)
    entries=ui.api("dialogue/"+thread["id"])["turns"]
    assert len(entries)==2 and all(t.get("transfer") and not t["replies"] for t in entries)


def updates(ui):
    ui.start_chat()
    text="晚间会议改在四点，请保留原议题。"
    if not ui.fresh:
        expect(ui.log).to_contain_text(text)
        return
    second=ui.ctx.new_page()
    try:
        second.goto(ui.origin+"/stage-e-genui.html",wait_until="commit")
        second.get_by_role("button",name="和Muse对话",exact=True).first.click()
        box=second.get_by_role("textbox",name="对话草稿")
        box.fill("核对开会时间")
        second.get_by_role("button",name="存为本机笔记",exact=True).first.click()
        expect(second.get_by_role("log")).to_contain_text("核对开会时间")
        # The first window should observe the committed room before its 30s fallback.
        ui.leave()
        expect(ui.p.locator(".org-home")).to_contain_text("核对开会时间",timeout=10000)
        ui.start_chat()
        expect(ui.log).to_contain_text("核对开会时间")
        box.fill(text)
        second.get_by_role("button",name="存为本机笔记",exact=True).first.click()
        expect(ui.log).to_contain_text(text,timeout=10000)
        ui.shot("second-window")
        ui.row["secondWindow"]=True
    finally:
        second.close()


def guide(ui):
    def trace():
        ui.tap("脉络")
        area=ui.p.locator(".room-trace .room-context").first
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()
        row=area.locator(".rc-title").first
        if row.get_attribute("aria-expanded")!="true":
            row.click()
        expect(area.locator(".rc-settings")).to_be_visible(timeout=20000)
        return area

    def ask(text,n):
        ui.inp.fill(text)
        ui.tap("发送")
        expect(ui.inp).to_have_value("",timeout=50000)
        expect(ui.log.locator(".room-answer")).to_have_count(n,timeout=900000)
        room=ui.api("dialogue")["rooms"][0]
        answers=ui.api("dialogue/"+room["id"])["turns"][-1]["replies"]
        reply,=answers
        assert reply["state"]=="answered" and reply["text"].strip()
        meter=reply["contextMeter"]
        assert meter.get("preferenceUsed") and reply["prompt"]+reply["completion"]<=meter["window"]
        ui.row.setdefault("observations",[]).append(dict(
            prompt=reply["prompt"],completion=reply["completion"],meter=meter))
        if n==2:
            ui.row["revisitFreeResource"]=not bool(re.search("买书架|购(买|置)书架|采购书架",reply["text"]))
        ui.shot("answer-"+str(n))
        return meter

    if ui.fresh:
        ui.tap("BOT")
        ui.tap("户部的档案")
        ui.tap("工作偏好与私有笔记",ui.aside)
        ui.aside.get_by_role("textbox",name="常驻指令").fill("请用「预算建议」开头，先说最关键的一条。")
        ui.tap("保存",ui.aside)
        expect(ui.btn("保存",ui.aside)).to_have_count(0,timeout=15000)
        ui.tap("发消息",ui.aside)
        ui.tap("连接本机模型，开始对话")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("2")
        ui.dialog.locator("summary").filter(has_text="处理器").click()
        ui.dialog.get_by_role("combobox",name="本机推理线程").select_option("4")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
        ui.tap("返回",ui.dialog)
        ask("社区图书角有三百元，先买书还是先买书架？用三十字给个建议。",1)
        area=trace()
        area.locator(".rc-settings summary").click()
        area.get_by_label("压缩阈值百分比").fill("1")
        ui.tap("保存设置",area)
        expect(ui.btn("批准压缩",area)).to_be_enabled(timeout=15000)
        ui.shot("pending-context")
        ui.tap("批准压缩",area)
        expect(ui.btn("撤回摘录",area)).to_be_enabled(timeout=15000)
        area.locator(".rc-settings summary").click()
        area.get_by_label("压缩方式").select_option("auto")
        ui.tap("保存设置",area)
        expect(area.locator(".rc-settings summary")).to_contain_text("自动压缩",timeout=15000)
        ui.tap("对话")
        meter=ask("沿用刚才的预算，书架免费。先做哪件事？不超过三十字。",2)
        assert meter["excerptUsed"] is True
        area=trace()
        expect(area).to_contain_text("自动")
        expect(ui.btn("第 2 轮原文",area)).to_be_visible()
        ui.shot("after-auto")
    else:
        ui.tap("和户部对话")
        area=trace()
        expect(ui.btn("第 2 轮原文",area)).to_be_visible()
        ui.tap("撤回摘录",area)
        expect(ui.btn("撤回摘录",area)).to_have_count(0)
        ui.shot("withdrawn")
        ui.tap("对话")
        expect(ui.log.locator(".room-answer")).to_have_count(2)
    usage=ui.record_usage("settled")
    assert usage["answered"]==usage["used"]==2 and not usage["reserved"] and not usage["unknown"]


def delivery(ui):
    first="小区共享书架，周六到货，接收人小安"
    second="第二批书架，先核对楼层"
    ui.start_chat()
    if not ui.fresh:
        expect(ui.log).to_contain_text(second,timeout=20000)
        assert ui.api("dialogue")["rooms"][0]["revision"]==2
        ui.shot("after-restart")
        return

    pattern=ui.origin+"/api/stage-e/dialogue/request/*"
    checks=[]
    def disconnect(route):
        assert route.request.method=="GET"
        checks.append(route.request.url.rsplit("/",1)[-1])
        route.abort()
    def write(text):
        ui.inp.fill(text)
        ui.tap("存为本机笔记")
        expect(ui.btn("取回草稿")).to_be_visible(timeout=25000)
    def entries():
        ui.tap("历史")
        box=ui.dialog.locator(".org-delivery")
        box.locator("summary").click()
        return box
    def copies(text):
        expect(ui.log.get_by_text(text,exact=True)).to_have_count(1,timeout=20000)
    ui.ctx.route(pattern,disconnect)
    write(first)
    assert "dialogue" not in ui.row["posts"]
    box=entries()
    expect(box).to_contain_text("等待投递")
    ui.shot("queued")
    # The only durable ticket is encrypted; no draft body may leak to Web Storage.
    proof=ui.p.evaluate("""async text=>{
      const db=await new Promise((ok,no)=>{const q=indexedDB.open("zhan.v9.delivery.v1");
        q.onsuccess=()=>ok(q.result);q.onerror=no;});
      const rows=await new Promise((ok,no)=>{const q=db.transaction("messages").objectStore("messages").getAll();
        q.onsuccess=()=>ok(q.result);q.onerror=no;});
      db.close();
      return rows.length===1 && rows[0].encrypted instanceof ArrayBuffer &&
        !new TextDecoder().decode(rows[0].encrypted).includes(text) &&
        !JSON.stringify([localStorage,sessionStorage,rows]).includes(text);
    }""",first)
    assert proof
    ui.row["encryptedTicket"]=True
    # The browser survives a reload. Two readers race for the same ticket.
    ui.p.reload(wait_until="commit")
    ui.btn("和Muse对话").wait_for()
    if ui.width<880:
        ui.tap("和Muse对话")
    sibling=ui.ctx.new_page()
    try:
        sibling.goto(ui.p.url,wait_until="commit")
        sibling.get_by_role("button",name="和Muse对话",exact=True).first.wait_for()
        ui.ctx.unroute(pattern)
        sibling.bring_to_front()
        expect(sibling.get_by_role("button",name="和Muse对话",exact=True).first).to_contain_text(
            "本机笔记",timeout=70000)
    finally:
        sibling.close()
        ui.p.bring_to_front()
    copies(first)
    assert ui.row["posts"].count("dialogue")==1
    box=entries()
    expect(box).to_contain_text("已送达",timeout=30000)
    ui.shot("delivered")
    ui.tap("返回",ui.dialog)
    before=len(checks)
    ui.ctx.route(pattern,disconnect)
    write(second)
    expect(ui.btn("重新排队")).to_be_visible(timeout=80000)
    assert len(checks)-before==4 and len(set(checks[before:]))==1
    assert ui.row["posts"].count("dialogue")==1
    ui.shot("stopped")
    ui.ctx.unroute(pattern)
    ui.tap("重新排队")
    expect(ui.inp).to_have_value("",timeout=20000)
    copies(second)
    assert ui.row["posts"].count("dialogue")==2
    assert ui.api("dialogue")["rooms"][0]["revision"]==2
    ui.row["recoveredPosts"]=2
    ui.row["stoppedAfter"]=len(checks)-before
    ui.shot("retried")


def evidence(ui):
    ui.tap("菜单与对话")
    ui.aside.get_by_role("searchbox",name="搜索工作台").fill("旧版目标")
    ui.aside.locator("[data-result]").filter(has_text="旧版目标与独审").first.click()
    area=ui.p.get_by_role("region",name="旧版目标与独审")
    ui.tap("旧版目标与独审",area)
    expect(area).to_contain_text("Orca 离线记录", timeout=20000)
    expect(area).to_contain_text("前置步骤 1")
    expect(area).to_contain_text("已调度 0 次")
    expect(area.locator("ol>li")).to_have_count(2)
    expect(area.locator("details")).to_have_count(0)
    assert ui.row["posts"].count("dialogue/evidence")==1
    ui.shot("steps")


def seatdocs(ui):
    label="社区书房分工"
    raw="书架由社区提供，不纳入本轮支出。\n"
    if ui.fresh:
        ui.start_chat()
        ui.prepare_group(label,"户部","工部")
        ui.tap("进入群聊",ui.dialog)
    else:
        ui.tap("进入群聊 "+label)
    ui.tap("脉络")
    ui.tap("席位记忆与风格")
    area=ui.p.get_by_role("region",name="席位资料")
    field=area.get_by_role("textbox",name="MEMORY.md 原文")
    expect(field).to_be_enabled(timeout=25000)
    if ui.fresh:
        for n,text in enumerate([raw,"临时修订，请另外核对。"],start=1):
            field.fill(text)
            ui.tap("保存资料",area)
            expect(ui.btn("导出原件",area)).to_be_enabled(timeout=20000)
            expect(field).to_have_value(text)
        area.locator("summary").filter(has_text="变更记录").click()
        area.locator(".sd-history").filter(has_text="第 1 版").first.click()
        expect(field).to_have_value(raw)
        ui.tap("恢复为新版本",area)
        expect(area.locator(".sd-history").first).to_contain_text("第 3 版",timeout=20000)
        ui.shot("restored")
    expect(field).to_have_value(raw)
    with ui.p.expect_download() as download:
        ui.tap("导出原件",area)
    assert download.value.path().read_bytes()==raw.encode()
    ui.row["verifiedFile"]=sha256(raw.encode()).hexdigest()
    who=area.get_by_label("资料所属成员")
    who.select_option(index=1)
    expect(field).to_have_value("",timeout=15000)
    expect(ui.btn("导出原件",area)).to_have_count(0)
    ui.tap("席位记忆与风格")
    ui.p.locator(".room-trace button").filter(has_text="活动与用量").first.click()
    timeline=ui.p.locator(".member-audit")
    timeline.locator("summary").first.click()
    timeline.get_by_label("审计类型").select_option("memory")
    expect(timeline.locator(".ma-event")).to_have_count(3,timeout=25000)
    timeline.locator(".ma-event summary").first.click()
    expect(timeline).to_contain_text("恢复席位记忆资料")
    expect(timeline).not_to_contain_text("书架由社区")
    ui.shot("audit")


def replay(ui):
    ui.menu("活动与用量")
    section=ui.p.locator(".orca-replay")
    section.locator("summary").first.click()
    rows=section.locator(".or-event")
    if ui.fresh:
        expect(section).to_contain_text("保留第 1 至 3 条",timeout=20000)
        ui.tap("从当前快照起跟踪",section)
        expect(section).to_contain_text("跟踪起点在第 3 条之后")
        ui.shot("start")
    elif ui.row["phase"]=="restart":
        expect(section).to_contain_text("这份副本还有 23 条可读",timeout=25000)
        seq=[]
        while len(seq)<23:
            batch=[int(s) for s in rows.locator("summary span").all_inner_texts()]
            assert batch and batch==list(range(4+len(seq),4+len(seq)+len(batch)))
            seq.extend(batch)
            if len(seq)==len(batch):
                rows.first.locator("summary").click()
                ui.shot("added")
            section.get_by_role("button",name=re.compile("^本页已看完")).click()
            expect(section.locator(".or-body > div").first).to_contain_text("已看到第 "+str(seq[-1])+" 条",timeout=15000)
        assert seq==list(range(4,27))
        ui.row["events"]=seq
        expect(rows).to_have_count(0)
        ui.shot("caught-up")
    else:
        expect(section).to_contain_text("接下来的 5 条已不在保留范围内",timeout=25000)
        expect(rows).to_have_count(0)
        ui.shot("gap")
        ui.tap("接受断档，从第 32 条起看",section)
        expect(rows.locator("summary span").first).to_have_text("32")
        ui.shot("continued")
