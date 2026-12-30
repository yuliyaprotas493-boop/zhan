"""One explicit return path, two local calls. Leave the app before the second starts."""
from time import monotonic

from playwright.sync_api import expect


def autohandoff(ui):
    topic = "周末书摊"
    question = "请核对这个建议，给一点实用提醒。只说一句，不超过十个字。"
    answers = ui.log.locator(".room-answer")
    mode = ui.p.get_by_role("combobox",name="谁来回答")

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
        ui.inp.fill("旧书摊需要带什么？只答一件物品，不超过六个字。")
        ui.tap("发送")
        expect(answers).to_have_count(1,timeout=920000)
        room, = ui.api("dialogue")["rooms"]
        first = ui.api("dialogue/"+room["id"])["turns"][0]["replies"][0]
        other, = [actor for actor in room["people"] if actor!=first["actor"]]
        ui.inp.fill(question)
        choices = ui.p.get_by_label("我点名交给另一位成员",exact=True)
        answers.first.click()
        expect(choices.locator("option[value='"+other+"']")).to_have_count(1)
        choices.select_option("roundtrip:"+other)
        expect(mode).to_have_value("roundtrip")
        expect(ui.btn("取消引用")).to_contain_text(first["text"])
        expect(ui.inp).to_have_value(question)
        expect(ui.btn("需 2 次 · 余 2 次")).to_be_visible()
        ui.shot("two-replies")
        ui.tap("取消引用")
        expect(mode).not_to_have_value("roundtrip")
        answers.first.click()
        choices.select_option("roundtrip:"+other)
        expect(ui.inp).to_have_value(question)
        before = ui.record_usage("draftOnly")
        assert before["used"]==1 and before["reserved"]==0
        ui.tap("发送")
        expect(ui.btn("停止回复")).to_be_visible(timeout=35000)
        expect(mode).not_to_have_value("roundtrip")
        ui.shot("reserved")
        # Unload the application. Only a read-only, same-origin JSON document
        # remains open. No composer, client polling loop or client-side handoff.
        url = ui.p.url
        assert ui.p.goto(ui.origin+"/api/stage-e/dialogue",wait_until="domcontentloaded").ok
        state = ui.api("dialogue")
        current, = state["rooms"]
        assert current["id"]==room["id"] and current["revision"]==2
        assert [j["actor"] for j in current["jobs"]]==[other,first["actor"]]
        assert [j["state"] for j in current["jobs"]] in (["queued","queued"],["running","queued"])
        assert state["usage"]["remaining"]==0 and state["usage"]["reserved"]>=1
        ui.record_usage("whileAway",state["usage"])
        assert ui.row["posts"].count("dialogue")==2
        deadline = monotonic()+1840
        while True:
            usage = ui.usage()
            if usage["running"]+usage["reserved"]==0:
                break
            assert monotonic()<deadline
            ui.p.wait_for_timeout(2000)
        assert usage["answered"]==3 and ui.row["posts"].count("dialogue")==2
        ui.row.update(completedWithoutApp=True,turnSubmissions=2)
        ui.p.goto(url,wait_until="commit")
    else:
        assert ui.usage()["model"] is None
    ui.tap("进入群聊 "+topic)
    expect(answers).to_have_count(3,timeout=30000)
    expect(mode).not_to_have_value("roundtrip")
    room, = ui.api("dialogue")["rooms"]
    original, pair = ui.api("dialogue/"+room["id"])["turns"]
    author, = original["replies"]
    other, returned = pair["replies"]
    assert pair["mode"]=="roundtrip" and pair["text"]==question
    assert pair["quote"]==dict(turn=original["id"],actor=author["actor"],name=author["name"],text=author["text"])
    assert author["actor"]==returned["actor"]!=other["actor"]
    assert all(r["state"]=="answered" and r["text"] for r in (author,other,returned))
    assert [r["contextMeter"]["required"] for r in (other,returned)]==[1,2]
    assert author["at"]<=other["handoff"]["at"]<=other["at"]<=returned["handoff"]["at"]<=returned["at"]
    assert ui.row["posts"].count("dialogue")==int(ui.fresh)*2
    ui.shot("settled")
    ui.tap("脉络")
    area = ui.p.locator(".room-handoffs")
    if not area.evaluate("el=>el.open"):
        area.locator("summary").first.click()
    expect(area).to_contain_text("本页已核对 2 次转交",timeout=35000)
    row = area.locator(".rh-round")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("转交并自动回传")
    if not row.evaluate("el=>el.open"):
        row.locator("summary").first.click()
    expect(row).to_contain_text("已回传给")
    expect(row.locator(".rh-source")).to_have_count(2)
    expect(ui.btn("请原作者看这条回复",row)).to_have_count(0)
    row.evaluate("el=>el.scrollIntoView({block:'center'})")
    ui.shot("two-receipts")
    row.get_by_role("button").filter(has_text="已回传给").click()
    located = ui.log.locator(".room-turn.located")
    expect(located).to_contain_text(question,timeout=20000)
    expect(located.locator(".room-answer")).to_have_count(2)
    expect(located.locator(".room-answer").last).to_contain_text(returned["text"])
    counts = ui.record_usage("settled")
    assert counts["used"]==counts["answered"]==3 and not any(counts[k] for k in ("running","unknown","reserved"))
    ui.row.update(roundtripTurns=1,automaticCalls=2,verifiedInputs=[1,2],returnedToAuthor=True)
    ui.shot("source-turn")
