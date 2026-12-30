"""Route real, offline replies. Never infer success from a declared model alone."""
from playwright.sync_api import expect


def modelroute(ui):
    primary, second = "Qwen3-4B-Q4_K_M", "Qwen2.5-Coder-7B-Instruct-Q4_K_M"
    before = ui.usage()
    assert not before["model"] and before["used"] == (0 if ui.fresh else 2)
    assert before["available"] == primary
    assert before.get("alternate") == (second if ui.fresh else None)
    ui.tap("BOT")
    ui.tap("户部的档案")
    ui.tap("工作偏好与私有笔记", ui.aside)
    choice = ui.aside.get_by_role("combobox", name="这位成员的模型")
    if ui.fresh:
        choice.select_option("code-first")
        expect(ui.aside).to_contain_text("后续提问使用", timeout=20000)
    expect(choice).to_have_value("code-first")
    choice.scroll_into_view_if_needed()
    ui.shot("member-route")
    ui.tap("打开对话", ui.aside)
    ui.tap("连接本机模型，开始对话" if ui.fresh else "仅本机记录")
    extra = ui.dialog.get_by_role("checkbox", name="同时启用第二个本机模型")
    if ui.fresh:
        expect(extra).not_to_be_checked()
        extra.check()
    else:
        expect(extra).to_have_count(0)
    ui.dialog.get_by_role("spinbutton",name="此次可用次数").fill("2" if ui.fresh else "1")
    ui.dialog.locator("summary").filter(has_text="处理器").click()
    ui.dialog.get_by_role("combobox",name="本机推理线程").select_option("4")
    ui.shot("model-grant")
    ui.tap("启用本机模型")
    expect(ui.btn("停用本机模型")).to_be_visible(timeout=90000)
    ui.tap("返回",ui.dialog)
    granted = ui.usage()
    assert bool(granted.get("dual")) == ui.fresh
    actor, = granted["routes"]
    assert granted["routes"][actor] == dict(model=second if ui.fresh else primary, backupUsed=not ui.fresh)
    expect(ui.p.get_by_text("将用 "+second if ui.fresh else "主用未启用，将用备用模型 "+primary, exact=True)).to_be_visible(timeout=30000)
    ui.shot("before-send")
    def send(question, n, model):
        ui.inp.fill(question)
        ui.tap("发送")
        expect(ui.inp).to_have_value("",timeout=60000)
        expect(ui.log.locator(".room-answer")).to_have_count(n, timeout=600000)
        topic = ui.api("dialogue")["rooms"][0]
        rows = ui.api("dialogue/"+topic["id"])["turns"]
        record = next(t for t in rows if t["text"]==question)
        answer, = record["replies"]
        assert answer["model"] == model and answer["state"]=="answered"
        assert answer["text"].strip() and answer["prompt"]>0 and answer["completion"]>0
        if model==second or n==2:
            proof = answer.get("totals",{}).get("calculation") or answer.get("calculation")
            expected = "120 − 3 × 25 = 45 元" if n==1 else "120 − 4 × 25 = 20 元"
            assert proof==expected
            ui.row["calculation"]=proof
            ui.row["modelAgreement"]=not answer["totals"]["attention"] if answer.get("totals") else None
        ui.row.setdefault("replies",[]).append({field:answer[field] for field in ("actor","model","prompt","completion","state")})
        ui.shot("reply-"+str(len(ui.row["replies"])))
        return rows,answer["actor"]
    if ui.fresh:
        _, respondent = send("预算为120元，买3本每本25元的书后，还剩多少钱？给出算式。",1,second)
        assert respondent==actor and ui.usage()["remaining"]==1
        ui.tap("新对话")
        ui.tap("新话题 Muse",ui.dialog)
        expect(ui.log.locator(".room-answer")).to_have_count(0)
        _, other = send("帮我给读书会起个四字的名字，给一个就好。",1,primary)
        assert other!=actor
    else:
        rows, respondent = send("上回列的书如果再买一本，还余多少？只用一句话回答。",2,primary)
        assert respondent==actor and len(rows)==2
        first, = rows[0]["replies"]
        assert first["actor"]==actor and first["model"]==second
        ui.row.update(sameMember=True, backupChosenBeforeCall=True, originalReplyPreserved=True)
    end = ui.usage()
    assert end["answered"] == end["used"] == end["limit"] == (2 if ui.fresh else 3)
    assert not end["reserved"] and not end["remaining"] and not end["unknown"]
    ui.row.update(sharedLimit=True, noAutomaticRetry=True)
