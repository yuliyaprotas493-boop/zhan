"""Two real local members; no imported history, synthetic receipts, or external work."""
from playwright.sync_api import expect


def roundtrip(ui):
    topic = "周日书市布置"
    draft = "请核对这条建议。只说一个要补充的物品，不超过八个字。"
    answers = ui.log.locator(".room-answer")

    def history(count):
        ui.tap("脉络")
        area = ui.p.locator(".room-handoffs")
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()
        expect(area).to_contain_text(f"本页已核对 {count} 次转交",timeout=35000)
        row = area.locator(".rh-round").filter(has=ui.p.locator("summary").filter(has_text="第 2 轮"))
        expect(row).to_have_count(1)
        if not row.evaluate("el=>el.open"):
            row.locator("summary").first.click()
        expect(row).to_contain_text("核对到 1 次转交")
        row.evaluate("el=>el.scrollIntoView({block:'center'})")
        return row

    if ui.fresh:
        ui.start_chat()
        ui.tap("连接本机模型，开始对话")
        ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("3")
        ui.tap("启用本机模型")
        expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
        ui.tap("返回",ui.dialog)
        ui.prepare_group(topic,"礼部")
        ui.tap("进入群聊",ui.dialog)
        expect(ui.p.locator(".room-title")).to_contain_text(topic,timeout=30000)
        ui.inp.fill("周日摆个旧书摊，最需要带什么？只答一件物品，不超过八个字。")
        ui.tap("发送")
        expect(answers).to_have_count(1,timeout=920000)
        room = ui.api("dialogue")["rooms"][0]
        path = "dialogue/"+room["id"]
        first = ui.api(path)["turns"][0]["replies"][0]
        target, = [actor for actor in room["people"] if actor!=first["actor"]]
        ui.inp.fill("该物品怎么用？请只回一句，不超过十个字。")
        answers.first.click()
        ui.p.get_by_label("我点名交给另一位成员",exact=True).select_option(target)
        expect(ui.btn("取消引用")).to_contain_text(first["text"])
        ui.tap("发送")
        expect(answers).to_have_count(2,timeout=920000)
        second = ui.api(path)["turns"][1]["replies"][0]
        assert second["state"]=="answered" and second["actor"]==target
        ui.inp.fill(draft)
        row = history(1)
        expect(row).not_to_contain_text("已回传")
        ui.shot("outward")
        ui.tap("请原作者看这条回复",row)
        expect(ui.btn("取消引用")).to_be_visible(timeout=20000)
        expect(ui.btn("取消引用")).to_contain_text(second["text"])
        expect(ui.inp).to_have_value(draft)
        mode = ui.p.get_by_role("combobox",name="谁来回答")
        expect(mode).to_have_value(first["actor"])
        assert len(ui.api(path)["turns"])==2
        usage = ui.record_usage("draftOnly")
        assert usage["answered"]==usage["used"]==2 and usage["reserved"]==0
        ui.shot("addressed")
        ui.tap("发送")
        expect(answers).to_have_count(3,timeout=920000)
    else:
        ui.tap("进入群聊 "+topic)
        expect(answers).to_have_count(3,timeout=25000)
    room, = ui.api("dialogue")["rooms"]
    one, two, three = ui.api("dialogue/"+room["id"])["turns"]
    a, b, c = (t["replies"][0] for t in (one,two,three))
    assert a["actor"]!=b["actor"] and a["actor"]==c["actor"]
    assert all(r["state"]=="answered" for r in (a,b,c))
    for prev, nxt, source in ((one,two,a),(two,three,b)):
        assert nxt["mode"]=="ask"
        assert nxt["quote"]==dict(turn=prev["id"],actor=source["actor"],name=source["name"],text=source["text"])
    assert three["text"]==draft
    row = history(2)
    expect(row).to_contain_text("已回传给")
    expect(ui.btn("请原作者看这条回复",row)).to_have_count(0)
    ui.shot("returned")
    row.get_by_role("button").filter(has_text="已回传给").click()
    located = ui.log.locator(".room-turn.located")
    expect(located).to_contain_text(draft,timeout=20000)
    expect(located.locator(".room-answer")).to_contain_text(c["text"])
    usage = ui.record_usage("settled")
    assert usage["answered"]==usage["used"]==3 and usage["reserved"]==usage["unknown"]==0
    ui.row.update(exactReferences=2,returnedToAuthor=True,preservedDraft=True)
    ui.shot("source-turn")
