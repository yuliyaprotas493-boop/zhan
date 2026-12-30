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
    ui.tap("记笔记 · 查职责",ui.aside)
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
    if ui.fresh:
        ui.tap("查看并引用",panel.locator(".rt-box"))
        excerpt=ui.p.get_by_role("region",name="引用同区原件")
        expect(excerpt).to_contain_text("户部")
        excerpt.get_by_label("查找原件内容").fill("核对")
        excerpt.get_by_label("选择第 2 行",exact=True).check()
        ui.tap("只看已选",excerpt)
        ui.shot("picked-lines")
        ui.tap("放入草稿",excerpt)
        expect(ui.inp).to_have_value(re.compile("逐一核对版次。"),timeout=16000)
        draft=ui.inp.input_value()
        assert sha256(raw).hexdigest() in draft and name in draft and "户部" in draft and "展签共" not in draft
        ui.shot("excerpt")
        ui.row["selectedOnly"]=True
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


def savings(ui):
    guide(ui,extended=True)


def guide(ui,*,extended=False):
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
        depth=ui.aside.get_by_role("combobox",name="回答深度")
        depth.select_option("brief")
        expect(ui.aside).to_contain_text("回答深度已改为简洁。",timeout=15000)
        depth.scroll_into_view_if_needed()
        ui.shot("answer-depth")
        ui.aside.get_by_role("textbox",name="常驻指令").fill("请用「预算建议」开头，先说最关键的一条。")
        ui.tap("保存",ui.aside)
        expect(ui.btn("保存",ui.aside)).to_have_count(0,timeout=15000)
        ui.tap("打开对话",ui.aside)
        ui.tap("连接本机模型，开始对话")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("2")
        ui.dialog.locator("summary").filter(has_text="处理器").click()
        ui.dialog.get_by_role("combobox",name="本机推理线程").select_option("4")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
        ui.tap("返回",ui.dialog)
        first="社区图书角有三百元，先买书还是先买书架？"
        if extended:
            first+=("社区发来了一段活动记录，希望你参考。书架的宽度还要等工作人员周四下午到场后复核。"
                    "我们准备给阅读角整理一份新的登记表，让志愿者每个星期日更新一次图书清单。"
                    "有居民愿意在周末来帮忙，门卫同意代收暂存的书籍。此前的阅读活动收到了几份意见，"
                    "小朋友想读桥梁书，家长们建议从低年级读物开始。"
                    "第一期只讨论用现有的三百元预算买书还是先买书架。")
        style=ask(first,1)
        assert style["answerDepth"]=="brief" and style["answerDepthUsed"] is True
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
        if extended or meter["excerptUsed"]:
            assert meter["excerptUsed"] is True and meter["excerptDeltaBytes"]<0
            assert meter["replaced"]==2 and meter["excerptAdded"]==0
            explanation="节省 "+str(-meter["excerptDeltaBytes"])+" 字节"
        else:
            assert meter["excerptSkip"]=="no_saving" and "excerptDeltaBytes" not in meter
            assert "replaced" not in meter
            explanation="已保留原文"
        assert meter["answerDepthUsed"] is False and meter["answerDepthSkip"]=="instruction"
        area=trace()
        expect(area).to_contain_text("自动")
        expect(area).to_contain_text(explanation)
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


def handovers(ui):
    label="社区书房选购"
    def proof():
        ui.tap("脉络")
        area=ui.p.locator(".room-handoffs")
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()
        expect(area).to_contain_text("本页已核对 1 次转交",timeout=25000)
        area.locator("summary").filter(has_text="引用转交").first.click()
        expect(area).to_contain_text("核对到 1 次转交")
        ui.shot("verified")
    if ui.fresh:
        ui.start_chat()
        ui.tap("连接本机模型，开始对话")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("2")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
        ui.tap("返回",ui.dialog)
        ui.prepare_group(label,"户部","工部")
        ui.tap("进入群聊",ui.dialog)
        ui.tap("脉络")
        ui.tap("席位记忆与风格")
        area=ui.p.get_by_role("region",name="席位资料")
        area.get_by_role("textbox",name="MEMORY.md 原文").fill("三楼可用预算是六百元。现有书架，不买新架。")
        ui.tap("保存资料",area)
        ui.tap("仅本次提问使用第 1 版",area)
        expect(ui.btn("移除本次席位资料")).to_be_visible(timeout=18000)
        ui.inp.fill("三楼能花多少钱，第一笔先买什么？请用一句话回答。")
        ui.shot("single-use")
        ui.tap("发送")
        expect(ui.log.locator(".room-answer")).to_have_count(1,timeout=920000)
        room=ui.api("dialogue")["rooms"][0]
        transcript=ui.api("dialogue/"+room["id"])["turns"]
        first=transcript[0]["replies"][0]
        assert first["state"]=="answered" and first["contextMeter"]["documentUsed"] is True
        assert first["contextMeter"]["documentRevision"]==1
        expect(ui.btn("移除本次席位资料")).to_have_count(0)
        ui.row["readBudget"]=bool(re.search("600|六百",first["text"]))
        follow="现场最先检查哪一项？简要说理由。"
        ui.inp.fill(follow)
        ui.log.locator(".room-answer").first.click()
        recipient=ui.p.get_by_label("我点名交给另一位成员",exact=True)
        expect(recipient.locator("option")).to_have_count(len(room["people"]))
        eligible={option.get_attribute("value") for option in recipient.locator("option").all()[1:]}
        assert eligible==set(room["people"])-{first["actor"]}
        target=recipient.locator("option").nth(1).get_attribute("value")
        assert target and target!=first["actor"]
        recipient.select_option(target)
        expect(ui.inp).to_have_value(follow)
        expect(ui.btn("取消引用")).to_contain_text(first["text"])
        ui.shot("addressed")
        ui.tap("发送")
        expect(ui.log.locator(".room-answer")).to_have_count(2,timeout=920000)
        second=ui.api("dialogue/"+room["id"])["turns"][-1]["replies"][0]
        assert second["actor"]==target and second["state"]=="answered" and "documentUsed" not in second["contextMeter"]
        ui.row.update(distinctActors=True,selectedVersion=1)
        ui.shot("response")
    else:
        ui.tap("进入群聊 "+label)
        expect(ui.log.locator(".room-answer")).to_have_count(2)
    proof()
    usage=ui.record_usage("settled")
    assert usage["answered"]==usage["used"]==2 and usage["reserved"]==usage["unknown"]==0


def reclaimed(ui):
    initial="早上先核对座位"
    original="周末书展需要两张桌子"
    updated="晚上核对值班表"
    ui.start_chat()
    if not ui.fresh:
        expect(ui.log).to_contain_text(initial)
        assert ui.api("dialogue")["rooms"][0]["revision"]==1
        return
    ui.inp.fill(initial)
    ui.tap("存为本机笔记")
    expect(ui.log).to_contain_text(initial,timeout=20000)
    sibling=ui.ctx.new_page()
    try:
        sibling.goto(ui.p.url,wait_until="commit")
        sibling.get_by_role("button",name="和Muse对话",exact=True).first.click()
        expect(sibling.get_by_role("log",name="消息记录")).to_contain_text(initial)
        ui.ctx.route(ui.origin+"/api/stage-e/dialogue/request/*",lambda r:r.abort())
        ui.p.bring_to_front()
        ui.inp.fill(original)
        ui.tap("存为本机笔记")
        expect(ui.btn("取回草稿")).to_be_visible(timeout=18000)
        sibling.bring_to_front()
        expect(sibling.get_by_role("button",name="取回草稿",exact=True)).to_be_visible(timeout=15000)
        ui.p.bring_to_front()
        ui.inp.fill(updated)
        ui.tap("取回草稿")
        expect(ui.btn("取回草稿")).to_have_count(0,timeout=20000)
        expect(ui.inp).to_have_value(updated)
        ui.shot("preserved")
        sibling.bring_to_front()
        other=sibling.get_by_role("textbox",name="对话草稿")
        other.fill("另一窗口独立编辑")
        expect(sibling.get_by_role("button",name="存为本机笔记",exact=True)).to_be_enabled(timeout=20000)
        ui.row["otherUnlocked"]=True
    finally:
        sibling.close()
        ui.p.bring_to_front()
    ui.p.wait_for_timeout(600)
    ui.p.reload(wait_until="commit")
    ui.p.get_by_role("button",name="继续编辑草稿").first.click()
    expect(ui.inp).to_have_value(updated)
    ui.tap("历史")
    box=ui.dialog.locator(".org-delivery")
    box.locator("summary").first.click()
    saved=box.locator(".returned-copy")
    saved.locator("summary").click()
    expect(saved).to_contain_text(original)
    assert ui.row["posts"].count("dialogue")==1
    assert ui.api("dialogue")["rooms"][0]["revision"]==1
    ui.row["recoveredOriginals"]=1
    ui.shot("recovered")
    ui.tap("移除副本",saved)
    ui.tap("确认移除副本",saved)
    expect(saved).to_have_count(0)
    ui.tap("返回",ui.dialog)
    expect(ui.inp).to_have_value(updated)


def ordered(ui):
    first="第一份先核对桌数"
    second="第二份再核对椅数"
    if ui.fresh:
        ui.start_chat()
        other=ui.ctx.new_page()
        order=[]
        checks=[]
        pattern=ui.origin+"/api/stage-e/dialogue/request/*"
        endpoint=ui.origin+"/api/stage-e/dialogue"
        def check(route):
            # The oldest room is offline while the second room could send.
            request=route.request.url.rsplit("/",1)[-1]
            checks.append(request)
            return route.abort() if request==checks[0] else route.fallback()
        def observe(r):
            if r.method=="POST" and r.url==endpoint:
                order.append(r.post_data_json.get("text"))
        try:
            other.goto(ui.p.url,wait_until="commit")
            other.get_by_role("button",name="BOT",exact=True).first.click()
            other.get_by_role("button",name="和户部对话",exact=True).first.click()
            other.get_by_role("textbox",name="对话草稿").fill(second)
            ui.ctx.route(pattern,check)
            ui.ctx.on("request",observe)
            ui.p.bring_to_front()
            ui.inp.fill(first)
            ui.tap("存为本机笔记")
            expect(ui.btn("取回草稿")).to_be_visible(timeout=25000)
            assert checks and not order
            other.bring_to_front()
            other.get_by_role("button",name="存为本机笔记",exact=True).first.click()
            expect(other.get_by_role("button",name="取回草稿",exact=True)).to_be_visible(timeout=20000)
            ui.p.bring_to_front()
            ui.tap("历史")
            book=ui.dialog.locator(".org-delivery")
            book.locator("summary").click()
            expect(book.locator(".rc-record small").filter(has_text="等待投递")).to_have_count(2,timeout=16000)
            assert len(set(checks))==1 and not order
            ui.shot("waiting-for-first")
            ui.ctx.unroute(pattern,check)
            ui.p.reload(wait_until="commit")
            ui.btn("和Muse对话").wait_for()
            for page,text,button in [(ui.p,first,"和Muse对话"),(other,second,None)]:
                page.bring_to_front()
                if button and ui.width<880:
                    ui.tap(button)
                expect(page.get_by_role("log",name="消息记录").get_by_text(text,exact=True)).to_have_count(1,timeout=65000)
            assert order==[first,second]
            ui.row.update(postCount=len(order),sameOrder=True,checkedOnce=len(set(checks))==1)
        finally:
            ui.ctx.remove_listener("request",observe)
            other.close()
    state=ui.api("dialogue")
    assert len(state["rooms"])==2 and all(r["revision"]==1 for r in state["rooms"])
    assert sorted(ui.api("dialogue/"+r["id"])["turns"][0]["text"] for r in state["rooms"])==sorted([first,second])


def lessonflow(ui):
    """Use only a tiny, independently checkable inventory task in a fresh private test office."""
    title="怎样分装这十二张展签？"
    option="按三组平分"
    method="分组时先试分再复核，逐组核对张数，最后核对展签编号有无缺漏或重复。"
    area=ui.p.get_by_role("region",name="本话题的成员经验")
    def detail():
        ui.menu("选择与经验")
        ui.tap("本话题的成员经验",area)
        area.locator(".ml-row").filter(has_text="第 1 轮").first.click()
    if ui.fresh:
        ui.start_chat()
        ui.tap("连接本机模型，开始对话")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("3")
        ui.dialog.locator("summary").filter(has_text="处理器").click()
        ui.dialog.get_by_role("combobox",name="本机推理线程").select_option("4")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
        ui.tap("返回",ui.dialog)
        ui.inp.fill("有十二张展签，平均分成三组。每组几张？只说数字和单位。")
        ui.tap("发送")
        answer=ui.log.locator(".room-answer")
        expect(answer).to_have_count(1,timeout=920000)
        ui.shot("answer")
        room=ui.api("dialogue")["rooms"][0]["id"]
        first=ui.api("dialogue/"+room)["turns"][0]["replies"][0]
        assert first["state"]=="answered" and re.search(r"(?:4|四)\s*张",first["text"])
        cards=list(range(1,13))
        batches=[cards[i::3] for i in range(3)]
        assert [len(b) for b in batches]==[4,4,4] and sorted(sum(batches,[]))==cards
        ui.row.update(groups=batches)
        answer.first.click()
        ui.tap("有帮助",ui.log)
        expect(ui.log).to_contain_text("有帮助",timeout=20000)
        ui.leave()
        ui.tap("记一件事")
        ui.p.locator(".wish-form textarea").fill(title)
        ui.tap("仅讨论")
        editor=ui.p.locator(".wish-editor")
        for text in (option,"先分两组再分层"):
            ui.tap("添加做法")
            editor.locator("textarea").fill(text)
            ui.tap("加入比较")
            expect(editor).to_be_hidden(timeout=30000)
        ui.p.locator(".wish-candidate").filter(has_text=option).get_by_role("button",name="考虑这个").click()
        editor.locator("textarea").fill("三组分别对应三个展柜。")
        ui.tap("记下这次选择")
        expect(editor).to_be_hidden(timeout=30000)
        ui.tap("记录实际结果")
        editor.locator("textarea").fill("实测用编号 1 到 12 依次轮流分组，三组各 4 张，合计 12 张，无缺号或重号。")
        editor.get_by_label("与预期相比").select_option("confirmed")
        ui.tap("保存结果")
        expect(editor).to_be_hidden(timeout=30000)
        ui.shot("observation")
        ui.tap("返回",ui.dialog)
        detail()
        ui.tap("关联实际结果",area)
        area.locator(".ml-row").filter(has_text=title).click()
        area.get_by_label("按实际结果写下做法").fill(method)
        ui.tap("我已核实并保存",area)
        expect(area).to_contain_text("本人已核实",timeout=22000)
        expect(area).to_contain_text("本人核实不代表独立审核")
        ui.shot("method")
        ui.tap("仅本次使用",area)
        expect(ui.btn("移除本次成员经验")).to_be_visible(timeout=20000)
        ui.inp.fill("沿用我选的做法，简述分完展签后要做哪两项检查。")
        ui.shot("selected")
        ui.tap("发送")
        expect(answer).to_have_count(2,timeout=920000)
        last=ui.api("dialogue/"+room)["turns"][1]["replies"][0]
        assert last["state"]=="answered" and last["contextMeter"]["lessonUsed"] is True
        assert first["actor"]==last["actor"]
        expect(ui.btn("移除本次成员经验")).to_have_count(0)
        ui.row.update(lessonUsed=True,independentApproval=False)
        ui.shot("used")
        ui.tap("新对话")
        ui.tap("新话题 Muse",ui.dialog)
        expect(answer).to_have_count(0)
        ui.tap("脉络")
        ui.p.locator(".room-trace .org-forward").filter(has_text="选择与经验").first.click()
        library=ui.p.get_by_role("region",name="其他话题的做法")
        with ui.p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/dialogue/lessons")) as trace:
            ui.tap("其他话题中核实过的做法",library)
        catalog=trace.value.json()
        chosen,=catalog["methods"]
        assert set(chosen)=={"source","turn","method","number","at","seal"}
        assert chosen["source"]==room and chosen["method"]==method and catalog["room"]!=room
        expect(library).to_contain_text(method,timeout=30000)
        expect(library).not_to_contain_text(title)
        ui.shot("available-method")
        ui.tap("带入本次单聊",library)
        expect(ui.btn("移除本次成员经验")).to_be_visible(timeout=18000)
        ui.inp.fill("按我选的做法给出两项检查。请用一句话。")
        ui.shot("method-only")
        with ui.p.expect_request(lambda r:r.method=="POST" and r.url.endswith("/dialogue")) as outbound:
            ui.tap("发送")
        body=outbound.value.post_data_json
        assert set(body["lesson"])=={"actor","turn","source","seal"} and body["lesson"]["source"]==room
        assert body["room"]==catalog["room"] and method not in str(body) and title not in str(body)
        expect(answer).to_have_count(1,timeout=920000)
        later,=ui.api("dialogue/"+catalog["room"])["turns"]
        reply,=later["replies"]
        assert reply["actor"]==first["actor"] and reply["state"]=="answered"
        assert reply["contextMeter"]["lessonUsed"] is True
        expect(ui.btn("移除本次成员经验")).to_have_count(0)
        ui.row.update(otherRoomUsed=True,sourceFieldsOnly=True)
        ui.shot("reused")
    else:
        ui.tap("和Muse对话")
        ui.tap("历史")
        ui.dialog.get_by_label("查找历史").fill("有十二张展签")
        ui.tap("和Muse对话",ui.dialog)
        expect(ui.log.locator(".room-answer")).to_have_count(2,timeout=25000)
        detail()
        expect(area).to_contain_text(method)
        expect(area).to_contain_text("已用于 2 次回复，其中其他话题 1 次")
        ui.shot("usage-version")
        ui.tap("撤回做法",area)
        expect(area).to_contain_text("已撤回")
        expect(ui.btn("仅本次使用",area)).to_have_count(0)
        ui.shot("withdrawn")
        ui.tap("返回",ui.p.get_by_role("region",name="选择与经验"))
        ui.tap("对话")
        ui.tap("历史")
        ui.dialog.get_by_label("查找历史").fill("按我选的做法")
        ui.tap("和Muse对话",ui.dialog)
        expect(ui.log.locator(".room-answer")).to_have_count(1,timeout=25000)
        ui.tap("脉络")
        ui.p.locator(".room-trace .org-forward").filter(has_text="选择与经验").first.click()
        library=ui.p.get_by_role("region",name="其他话题的做法")
        ui.tap("其他话题中核实过的做法",library)
        expect(library).to_contain_text("暂无可用做法",timeout=25000)
        expect(library).not_to_contain_text(method)
        assert ui.usage()["answered"]==3 and not ui.usage()["reserved"]
        ui.shot("withdrawal-propagates")


def samewords(ui):
    first="新仓库交接"
    same="周五见，带上索引表。"
    ui.start_chat()
    if not ui.fresh:
        expect(ui.log.get_by_text(same,exact=True)).to_have_count(1)
        assert ui.api("dialogue")["rooms"][0]["revision"]==2
        return
    ui.inp.fill(first)
    ui.tap("存为本机笔记")
    expect(ui.log).to_contain_text(first)
    other=ui.ctx.new_page()
    try:
        other.goto(ui.p.url,wait_until="commit")
        other.get_by_role("button",name="和Muse对话",exact=True).first.click()
        expect(other.get_by_role("log",name="消息记录")).to_contain_text(first)
        otherbox=other.get_by_role("textbox",name="对话草稿")
        otherbox.fill(same)
        ui.p.bring_to_front()
        ui.inp.fill(same)
        path=ui.origin+"/api/stage-e/dialogue/request/*"
        ui.ctx.route(path,lambda r:r.abort())
        other.bring_to_front()
        other.get_by_role("button",name="存为本机笔记",exact=True).first.click()
        expect(other.get_by_role("button",name="取回草稿",exact=True)).to_be_visible(timeout=30000)
        ui.p.bring_to_front()
        expect(ui.btn("取回草稿")).to_be_visible(timeout=30000)
        expect(ui.inp).to_have_value(same)
        ui.ctx.unroute(path)
        expect(ui.log.get_by_text(same,exact=True)).to_have_count(1,timeout=50000)
        expect(ui.btn("取回草稿")).to_have_count(0)
        expect(ui.inp).to_have_value(same)
        other.bring_to_front()
        expect(otherbox).to_have_value("",timeout=30000)
        ui.p.bring_to_front()
        ui.shot("same-words-retained")
        expect(ui.inp).to_have_value(same)
        assert ui.row["posts"].count("dialogue")==2
        ui.row.update(ownDraftKept=True,sendingDraftCleared=True)
    finally:
        other.close()


def grantgap(ui):
    opening="第一批入库已核对"
    private="草稿尚未交接，请保留到核对完成"
    after="授权恢复后的新记录"
    if not ui.fresh:
        ui.start_chat()
        expect(ui.log).to_contain_text(after)
        expect(ui.log).not_to_contain_text(private)
        assert ui.api("dialogue")["rooms"][0]["revision"]==2
        return
    ui.start_chat()
    ui.inp.fill(opening)
    ui.tap("存为本机笔记")
    expect(ui.log).to_contain_text(opening,timeout=30000)
    ui.inp.fill(private)
    ui.p.wait_for_function("() => !!sessionStorage.getItem('zhan.v9.book.reload')")
    lost=ui.ctx.new_cdp_session(ui.p)
    lost.send("Network.enable")
    listing=ui.origin+"/api/stage-e/workspaces"
    attempts=[]
    def offline(r):
        attempts.append(1)
        r.abort()
    ui.p.route(listing,offline)
    with ui.p.expect_event("requestfailed",predicate=lambda req:req.resource_type=="eventsource"):
        lost.send("Page.stopLoading")
    expect(ui.inp).to_have_count(0,timeout=15000)
    ui.p.wait_for_timeout(24500)
    assert attempts
    expect(ui.inp).to_have_count(0)
    expect(ui.p.locator("body")).not_to_contain_text(private)
    ui.shot("checking")
    marker=ui.home/"data/zhan/personal/desk/DELIBERATIONS_REVOKED"
    marker.touch(mode=0o600,exist_ok=False)
    try:
        denial=ui.p.evaluate("async()=> (await fetch('/api/stage-e/dialogue')).status")
        assert denial==403
    finally:
        marker.unlink()
    ui.p.unroute(listing,offline)
    expect(ui.btn("和Muse对话")).to_be_visible(timeout=55000)
    ui.tap("和Muse对话")
    expect(ui.log).to_contain_text(opening)
    expect(ui.inp).to_have_value("")
    ui.p.wait_for_function("() => !sessionStorage.getItem('zhan.v9.book.reload')")
    ui.shot("granted-again")
    ui.inp.fill(after)
    ui.tap("存为本机笔记")
    expect(ui.log).to_contain_text(after,timeout=30000)
    assert ui.row["posts"].count("dialogue")==2
    ui.row.update(missedGrant=True,staleDraftDiscarded=True,failedLists=len(attempts))
    lost.detach()


def shelves(ui):
    """Four real rooms with full texts. A real quota rejection must leave all four recoverable."""
    if not ui.fresh:
        assert ui.api("dialogue")["rooms"]==[]
        expect(ui.btn("继续编辑草稿")).to_have_count(0)
        return
    ui.tap("BOT")
    names=ui.p.get_by_role("button",name=re.compile(r"^和.{1,20}对话$"))
    expect(names.first).to_be_visible()
    labels=list(dict.fromkeys(x.get_attribute("aria-label") for x in names.all() if x.is_visible()))
    labels=[name for name in labels if name and "Muse" not in name][:4]
    assert len(labels)==4,labels
    editor=ui.p.get_by_role("textbox",name="创作文稿")
    def switch(label):
        ui.tap("BOT")
        ui.tap(label)
        ui.tap("创作")
    def leave():
        ui.tap("对话")
        ui.leave()
    def load(i):
        return str(i+1)+"号稿："+("书" if i<3 else "a")*29996
    for i,label in enumerate(labels):
        switch(label)
        editor.fill(load(i))
        expect(ui.p.get_by_text(re.compile("30000 字 · 本次连接内可刷新续写"))).to_be_visible(timeout=19000)
        if i<3:
            leave()
    ui.shot("four-saved")
    # Only the test namespace in this ephemeral context. Fill storage until even
    # a slightly bigger ciphertext really fails. Never modify an application key.
    proof=ui.p.evaluate("""() => {
      let size=0,i=0;
      for(const exp of [16,12,8]) for(let n=0;n<110;n++) {
        try { sessionStorage.setItem('qa-shelves.'+(++i),'a'.repeat(2**exp));size+=2**exp; }
        catch(e) {if(e.name!=='QuotaExceededError') throw e;break;}
      }
      return {size,encrypted:!JSON.stringify(sessionStorage).includes("号稿：")};
    }""")
    assert proof["size"]>0 and proof["encrypted"]
    content="第四稿扩展"+"本"*29995
    editor.fill(content)
    expect(ui.p.get_by_text(re.compile("草稿未能完整保存")).first).to_be_visible(timeout=18000)
    with ui.p.expect_download() as receive:
        ui.tap("下载")
    assert receive.value.path().read_text()==content
    ui.shot("storage-full")
    ui.p.evaluate("""()=>Object.keys(sessionStorage).filter(k=>k.startsWith('qa-shelves.')).forEach(k=>sessionStorage.removeItem(k))""")
    ui.p.reload(wait_until="commit")
    ui.btn("和Muse对话").wait_for()
    expect(ui.p.get_by_text(re.compile("上次写入中断")).first).to_be_visible(timeout=25000)
    expect(ui.btn("知道了")).to_be_visible()
    ui.tap("知道了")
    for i,label in enumerate(labels):
        switch(label)
        expect(editor).to_have_value(load(i))
        if i==3: ui.shot("four-recovered")
        leave()
    ui.row.update(recoveredCharacters=4*30000,rooms=4,priorSnapshotIntact=True,
                  encrypted=proof["encrypted"],downloadedNewRevision=True)


def sleepack(ui):
    first="一批物料先交接"
    second="第二批按新清单核对"
    ui.start_chat()
    if not ui.fresh:
        for text in (first,second):
            expect(ui.log.get_by_text(text,exact=True)).to_have_count(1)
        assert ui.api("dialogue")["rooms"][0]["revision"]==3
        return
    ui.inp.fill("本周交接目录")
    ui.tap("存为本机笔记")
    expect(ui.log).to_contain_text("本周交接目录",timeout=30000)
    pattern=ui.origin+"/api/stage-e/dialogue/request/*"
    ui.p.route(pattern,lambda route:route.abort())
    ui.inp.fill(first)
    ui.tap("存为本机笔记")
    expect(ui.btn("取回草稿")).to_be_visible(timeout=25000)
    ui.shot("staged")
    sibling=ui.ctx.new_page()
    cdp=ui.ctx.new_cdp_session(ui.p)
    def wake():
        cdp.send("Page.setWebLifecycleState",{"state":"active"})
        ui.p.bring_to_front()
    try:
        from zhan_organization_cases_stream import observe_freeze,verified_resume
        original=ui.p.url
        observe_freeze(ui.p)
        sibling.bring_to_front()
        ui.p.wait_for_function("()=>document.hidden",polling=200,timeout=12000)
        cdp.send("Page.setWebLifecycleState",{"state":"frozen"})
        ui.p.unroute(pattern)
        sibling.goto(original,wait_until="commit")
        sibling.get_by_role("button",name="和Muse对话",exact=True).first.click()
        expect(sibling.get_by_text(first,exact=True).first).to_be_visible(timeout=72000)
        sibling.get_by_role("textbox",name="对话草稿").fill(second)
        ui.ctx.route(pattern,lambda route:route.abort())
        sibling.get_by_role("button",name="存为本机笔记",exact=True).first.click()
        expect(sibling.get_by_role("button",name="取回草稿",exact=True).first).to_be_visible(timeout=22000)
        ui.ctx.unroute(pattern)
        expect(sibling.get_by_text(second,exact=True).first).to_be_visible(timeout=72000)
        ids=[]
        def trace(request):
            if "/dialogue/request/" in request.url: ids.append(request.url.rsplit("/",1)[-1])
        ui.p.on("request",trace)
        wake()
        ui.row["lifecycle"]=verified_resume(ui.p)
        expect(ui.inp).to_have_value("",timeout=65000)
        for text in (first,second):
            expect(ui.log.get_by_text(text,exact=True)).to_have_count(1,timeout=35000)
        assert len(ids)>=1
        assert ui.row["posts"].count("dialogue")==3
        ui.row.update(checksAfterResume=len(ids),registered=3)
        ui.shot("acknowledged")
    finally:
        wake()
        cdp.detach()
        sibling.close()


def delegate(ui):
    """One group request, two reservations and an attribution proof. No owner approval by a BOT."""
    title="社区书房采购"
    question="书房有300元，买十本书，每本20元，还剩多少？请用一句话答。"
    def proof():
        ui.tap("脉络")
        area=ui.p.locator(".room-handoffs")
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()
        expect(area).to_contain_text("本页已核对 1 次转交",timeout=32000)
        area.locator("summary").filter(has_text="负责人汇总").first.click()
        expect(area).to_contain_text("核对到 1 次转交")
        area.get_by_text("负责人汇总",exact=False).first.scroll_into_view_if_needed()
        ui.shot("proof")
    def member_proof(*,approve=False):
        ui.tap("对话")
        ui.leave()
        # Entering from the task queue returns to Tasks on a narrow screen.
        if ui.width<880 and not ui.btn("BOT").is_visible():
            ui.tap("菜单与对话")
            ui.p.get_by_label("搜索工作台").fill("BOT 与当前回复")
            ui.p.locator(".drawer-results").get_by_text("BOT 与当前回复",exact=True).first.click()
        else:
            ui.tap("BOT")
        ui.p.get_by_role("button",name=re.compile("^Muse.*的档案$")).first.click()
        profile=ui.p.get_by_role("region",name="成员档案")
        feed=profile.locator(".room-handoffs")
        expect(feed).to_have_count(1)
        feed.locator("summary").filter(has_text="成员转交记录").first.click()
        for phrase in [title,"转给该成员","户部","已核对原文并收到回复"]:
            expect(feed).to_contain_text(phrase,timeout=25000)
        jump=ui.btn("看转交 · 第 1 轮",feed)
        jump.scroll_into_view_if_needed()
        ui.shot("member-handoff")
        profile.locator("summary").filter(has_text="负责的群与中断回复").first.click()
        ui.tap("查看本群待批压缩",profile)
        action=ui.btn("批准压缩",profile)
        expect(action).to_be_enabled(timeout=20000)
        action.scroll_into_view_if_needed()
        ui.shot("owner-decision")
        if approve:
            action.click()
            expect(profile).to_contain_text("「"+title+"」已批准压缩",timeout=30000)
            expect(action).to_have_count(0)
            ui.shot("owner-approved")
            jump.click()
            expect(ui.log).to_contain_text(question,timeout=23000)
            assert ui.row["posts"].count("dialogue")==0
        return profile
    def balance(room):
        turn,=ui.api("dialogue/"+room["id"])["turns"]
        reports=[r.get("totals",{}) for r in turn["replies"]]
        assert len(reports)==2 and all(r.get("scope")=="balance" and
                r.get("calculation")=="300 − 10 × 20 = 100 元" for r in reports),reports
        expect(ui.log.locator(".room-total summary").filter(has_text="余额核对")).to_have_count(2)
        for i,report in enumerate(reports):
            entry=ui.log.locator(".room-total").nth(i)
            expect(entry.locator("summary")).to_contain_text(report["note"])
            if not entry.evaluate("e=>e.open"):entry.locator("summary").click()
            expect(entry.locator("span").first).to_have_text(report["calculation"])
        ui.row["recalculated"]=reports
        ui.shot("balances")

    if ui.fresh:
        ui.start_chat()
        ui.tap("连接本机模型，开始对话")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("2")
        ui.dialog.locator("summary").filter(has_text="处理器").click()
        ui.dialog.get_by_role("combobox",name="本机推理线程").select_option("4")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=100000)
        ui.tap("返回",ui.dialog)
        ui.prepare_group(title,"户部","工部")
        expect(ui.dialog.locator(".org-picks button")).to_have_count(3)
        ui.tap("进入群聊",ui.dialog)
        routing=ui.p.get_by_role("combobox",name="谁来回答")
        expect(routing).to_be_visible(timeout=30000)
        room=ui.api("dialogue")["rooms"][0]
        assert len(room["people"])==3 and room["kind"]=="group"
        routing.select_option("brief")
        ui.inp.fill("文案和预算如何安排")
        ui.inp.fill(question)
        order=ui.p.locator(".rh-order")
        expect(order.locator("summary")).to_contain_text("户部")
        expect(order.locator("summary")).to_contain_text("Muse")
        order.locator("summary").click()
        expect(order).to_contain_text("共需 2 次回复")
        expect(order).not_to_contain_text("工部")
        ui.shot("preview")
        order.locator("summary").click()
        ui.tap("发送")
        expect(ui.log).to_contain_text(question,timeout=40000)
        ui.leave()
        ui.tap("菜单与对话")
        ui.p.get_by_label("搜索工作台").fill("任务")
        ui.p.locator(".drawer-results").get_by_text("任务",exact=True).first.click()
        queue=ui.p.get_by_role("region",name="成员回复进度")
        expect(queue).to_contain_text(title,timeout=20000)
        expect(queue).to_contain_text("户部")
        expect(queue).to_contain_text("Muse")
        expect(queue).not_to_contain_text("工部")
        queue.scroll_into_view_if_needed()
        ui.shot("reply-queue")
        queue.locator(".org-forward").first.click()
        expect(ui.log.locator(".room-answer")).to_have_count(2,timeout=1800000)
        ui.shot("answers")
        turn,=ui.api("dialogue/"+room["id"])["turns"]
        rows=turn["replies"]
        assert turn["mode"]=="brief" and len(rows)==2
        assert rows[0]["name"].startswith("户部") and rows[1]["actor"]==room["lead"]
        assert rows[1]["contextMeter"]["required"]==1 and rows[0]["contextMeter"]["required"]==0
        assert all(r["state"]=="answered" for r in rows)
        assert ui.row["posts"].count("dialogue")==1
        balance(room)
        expected=300-10*20
        ui.row.update(members=3,actualRecipients=2,leadLast=True,requests=1,expectedBalance=expected,
                      statesBalance=[bool(re.search(r"(?:100|一百)\s*元",r["text"])) for r in rows])
        proof()
        area=ui.p.locator(".room-trace .room-context").first
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()
        head=area.locator(".rc-title").first
        if head.get_attribute("aria-expanded")!="true":
            head.click()
        area.locator(".rc-settings summary").click()
        area.get_by_label("压缩阈值百分比").fill("1")
        ui.tap("保存设置",area)
        expect(ui.btn("批准压缩",area)).to_be_enabled(timeout=19000)
        profile=member_proof()
        routine=profile.get_by_role("region",name="成员例程")
        ui.tap("定时例程",routine)
        routine.get_by_label("例程内容").select_option("lead")
        expect(routine).to_contain_text("当前负责 · 1 个话题",timeout=22000)
        expect(routine).to_contain_text("待我定压缩")
        expect(routine).to_contain_text("最近实测水位")
        expect(routine).to_contain_text(title)
        routine.locator("li").first.scroll_into_view_if_needed()
        ui.shot("watch")
        routine.get_by_role("button",name=re.compile("水位.*第 1 轮")).first.click()
        expect(ui.log).to_contain_text(question,timeout=22000)
        ui.shot("locate")
    else:
        ui.tap("进入群聊 "+title)
        expect(ui.log.locator(".room-answer")).to_have_count(2,timeout=20000)
        balance(ui.api("dialogue")["rooms"][0])
        proof()
        area=ui.p.locator(".room-trace .room-context").first
        if not area.evaluate("el=>el.open"):area.locator("summary").first.click()
        head=area.locator(".rc-title").first
        if head.get_attribute("aria-expanded")!="true":head.click()
        expect(ui.btn("批准压缩",area)).to_be_enabled(timeout=20000)
        ui.shot("decision-preserved")
        member_proof(approve=True)
        ui.leave()
        ui.tap("菜单与对话")
        ui.p.get_by_label("搜索工作台").fill("任务树")
        ui.p.locator(".drawer-results").get_by_text("谁等谁",exact=True).first.click()
        tree=ui.p.get_by_role("region",name="本机回复任务",exact=True)
        expect(tree).to_contain_text("共 2 次分工",timeout=25000)
        expect(tree).to_contain_text("2 条已回复")
        line=tree.locator(".pj-round")
        expect(line).to_have_count(1)
        expect(line).to_contain_text(title)
        expect(line).to_contain_text("负责人汇总")
        expect(line.locator("li").first).to_contain_text("户部")
        expect(line.locator("li").last).to_contain_text("Muse")
        expect(line.locator("li").last).to_contain_text("汇总 户部")
        expect(line).not_to_contain_text("工部")
        ui.shot("dependencies")
        ui.tap("队列",ui.p.get_by_role("region",name="个人任务视图"))
        tree.get_by_label("按回复状态筛选").select_option("running")
        expect(tree).to_contain_text("没有符合条件的轮次")
        tree.get_by_label("按回复状态筛选").select_option("answered")
        expect(line).to_contain_text("第 1 轮")
        ui.shot("delivered")
        line.locator(".pj-title").click()
        expect(ui.log).to_contain_text(question,timeout=25000)
        assert ui.row["posts"].count("dialogue")==0
        ui.row["frozenDependencies"]=True
    counts=ui.record_usage("settled")
    assert counts["used"]==counts["answered"]==2 and not counts["reserved"] and not counts["unknown"]
