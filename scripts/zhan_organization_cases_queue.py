"""Real private journal in two tabs, interrupted local acknowledgement and two member replies."""
from time import monotonic

from playwright.sync_api import expect


def book(ui):
    ui.tap("历史")
    box=ui.dialog.locator(".org-delivery")
    box.locator("summary").first.click()
    expect(box.get_by_role("group",name="消息与回复进度")).to_be_visible(timeout=20000)
    return box


def order_mail(ui):
    first,second="核对展示架","优先清点图书"
    other=ui.ctx.new_page()
    endpoint=ui.origin+"/api/stage-e/dialogue"
    held=[]
    def hold(route):
        if route.request.method=="POST" and route.request.post_data_json["text"]==second:
            held.append(route)
        else:
            route.fallback()
    try:
        other.goto(ui.p.url,wait_until="commit")
        other.get_by_role("button",name="BOT",exact=True).first.click()
        other.get_by_role("button",name="和户部对话",exact=True).first.click()
        other.get_by_role("textbox",name="对话草稿").fill(second)
        ui.p.bring_to_front()
        ui.inp.fill(first)
        ui.ctx.set_offline(True)
        ui.tap("存为本机笔记")
        expect(ui.btn("取回草稿")).to_be_visible(timeout=22000)
        other.bring_to_front()
        other.get_by_role("button",name="存为本机笔记",exact=True).first.click()
        expect(other.get_by_role("button",name="取回草稿",exact=True)).to_be_visible(timeout=22000)
        ui.p.bring_to_front()
        box=book(ui)
        rows=box.locator(".rc-record")
        state=box.get_by_label("筛选消息投递")
        expect(rows).to_have_count(2,timeout=22000)
        expect(rows.first).to_contain_text("Muse")
        ui.tap("移到队首",rows.last)
        expect(rows.first).to_contain_text("户部")
        state.select_option("first")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("户部")
        expect(rows).to_contain_text("队首")
        state.select_option("queued")
        ui.tap("暂停投递",rows.last)
        expect(rows).to_have_count(1)
        state.select_option("paused")
        expect(rows).to_contain_text("Muse")
        ui.shot("paused")
        other.close()
        ui.p.route(endpoint,hold)
        ui.ctx.set_offline(False)
        state.select_option("sending")
        expect(rows).to_contain_text("正在投递",timeout=20000)
        expect(box).to_contain_text("发送中 1 条")
        ui.shot("sending")
        assert len(held)==1
        result=held[0].fetch(max_retries=0,max_redirects=0)
        assert result.status==200 and result.json()["actionAllowed"] is False
        result.dispose()
        held.pop().abort()
        ui.p.unroute(endpoint,hold)
        state.select_option("error")
        expect(rows).to_contain_text("送达待核",timeout=20000)
        ui.shot("uncertain")
        ui.tap("只查回执",box)
        expect(rows).to_have_count(0,timeout=22000)
        expect(box).to_contain_text("没有符合筛选条件的消息")
        state.select_option("paused")
        ui.tap("恢复投递",box)
        state.select_option("delivered")
        expect(rows).to_have_count(2,timeout=25000)
        expect(box).to_contain_text("已送到 2 条")
        expect(box).to_contain_text("在跑 0 人")
        rooms=ui.api("dialogue")["rooms"]
        assert len(rooms)==2 and all(r["revision"]==1 and not r["jobs"] for r in rooms)
        assert {ui.api("dialogue/"+r["id"])["turns"][0]["text"] for r in rooms}=={first,second}
        ui.row.update(notes=2,lostReceipts=1,promoted=True,heldAndResumed=True)
        ui.shot("delivered")
    finally:
        ui.ctx.set_offline(False)
        if not other.is_closed():
            other.close()
        for route in held:
            route.abort()
    ui.tap("返回",ui.dialog)


def queue(ui):
    topic="图书交换会"
    ui.start_chat()
    if ui.fresh:
        order_mail(ui)
        ui.tap("对话工具")
        ui.tap("模型与用量")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("2")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
        ui.tap("返回",ui.dialog)
        ui.inp.fill("")
        ui.prepare_group(topic,"礼部")
        ui.tap("进入群聊",ui.dialog)
        expect(ui.p.locator(".room-title")).to_contain_text(topic,timeout=30000)
        ui.p.get_by_role("combobox",name="谁来回答").select_option(label="分别回答")
        ui.inp.fill("下周的图书交换会需要提前准备哪些物资？请分别给出三条具体建议。")
        ui.tap("发送")
        expect(ui.btn("停止回复")).to_be_visible(timeout=35000)
        deadline=monotonic()+40
        while ui.usage()["running"]!=1:
            assert monotonic()<deadline
            ui.p.wait_for_timeout(250)
        box=book(ui)
        expect(box).to_contain_text("在跑 1 人",timeout=20000)
        expect(box).to_contain_text("排队中 1 人")
        ui.tap("本机回复",box)
        lanes=box.locator(".dq-lane")
        expect(lanes).to_have_count(2)
        expect(lanes.first).to_contain_text("在跑")
        expect(lanes.last).to_contain_text("排队中")
        expect(lanes.first).to_contain_text("浏览器回执一致",timeout=15000)
        ui.shot("workers")
        ui.tap("排队中 1 人",box)
        expect(lanes).to_have_count(1)
        expect(lanes).to_contain_text("排队中")
        ui.tap("在跑 1 人",box)
        expect(lanes).to_have_count(1)
        expect(lanes).to_contain_text("在跑")
        lanes.locator("button").click()
        expect(ui.log.locator(".room-turn.located")).to_be_visible(timeout=20000)
        ui.tap("回到最新")
        ui.tap("停止回复")
        expect(ui.btn("停止回复")).not_to_be_visible(timeout=45000)
        ui.row.update(jump=True,activePeople=1,waitingPeople=1)
    state=ui.api("dialogue")
    group=next(room for room in state["rooms"] if room["title"]==topic)
    outcome=[job["state"] for job in group["jobs"]]
    assert outcome==["unknown","cancelled"]
    assert state["usage"]["unknown"]==1 and state["usage"]["reserved"]==0
    box=book(ui)
    ui.tap("本机回复",box)
    lanes=box.locator(".dq-lane")
    expect(lanes).to_have_count(2,timeout=20000)
    expect(box).to_contain_text("在跑 0 人")
    expect(box).to_contain_text("排队中 0 人")
    if not ui.fresh:
        expect(box).not_to_contain_text("浏览器回执一致")
    ui.shot("after-stop" if ui.fresh else "restored")
    box.get_by_label("筛选成员回复").select_option("cancelled")
    expect(lanes).to_have_count(1)
    expect(lanes).to_contain_text("已取消")
    box.get_by_label("筛选成员回复").select_option("unknown")
    expect(lanes).to_have_count(1)
    expect(lanes).to_contain_text("结果待核")
    box.get_by_label("筛选成员回复").select_option("all")
    box.get_by_label("选择回复成员").select_option(group["jobs"][0]["actor"])
    expect(lanes).to_have_count(1)
    expect(lanes).to_contain_text("结果待核")
    ui.row.update(replyStates=outcome,actorFiltered=True)
