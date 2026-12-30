"""Browser-only native record comparison using the pinned offline books trials."""
from base64 import b64encode
from hashlib import sha256
import json


TRIALS=[
    ("fabbf92fd6c9560829cfa0dbc97bec0df1427c22e79672dfdc36ea5bed636b8d",
     "bc281a7eff13b642ca023467f0e7e7824f3bd53d869a45113ea9f0d36380ed3b"),
    ("16c1e8f5f2bd048d04bdb3870595b9d041b33d2ed9ee4636000ad5b519547afb",
     "719cdb206566fc67490f9c3cdecdfa8e0018d230eece7e2d206ed69649d4f0d6"),
]


def _sample(root,digests):
    assert root.is_absolute() and root.resolve()==root
    result,=(root/"results").glob("*.json")
    journal=root/"messages.jsonl"
    for path in (journal,result):
        assert path.resolve()==path and path.is_file() and 0<path.stat().st_size<=4096
    raw,original=journal.read_bytes(),result.read_bytes()
    assert (sha256(raw).hexdigest(),sha256(original).hexdigest())==digests
    row=json.loads(raw)
    assert json.loads(original)==row and result.stem==row["id"] and row["member"]=="opencode-free"
    return row,dict(name=journal.name,mimeType="application/x-ndjson",buffer=raw),dict(
        name=result.name,mimeType="application/json",buffer=original)


def crewresults(ui):
    from playwright.sync_api import expect
    p=ui.p
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    samples=[_sample(root,digest) for root,digest in zip(ui.crew_results,TRIALS,strict=True)]
    denied,answered=samples[:2]
    question=answered[0]["message"].encode()
    reply=answered[0]["reply"].encode()
    assert answered[0]["ok"] is True and denied[0]["ok"] is False
    assert all(row["message"].encode()==question for row,_,_ in samples)
    digest=sha256(question).hexdigest()
    reply_digest=sha256(reply).hexdigest()
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("频道任务")
    p.locator(".drawer-results").get_by_text("频道任务",exact=True).click()
    desk=p.get_by_role("region",name="频道记录")
    title=desk.locator("summary").filter(has_text="CrewVela 原件核对")
    title.click()
    area=desk.locator("details").filter(has=p.locator("summary").filter(has_text="CrewVela 原件核对"))
    sensitive=[question,reply,digest.encode(),reply_digest.encode()]
    for row,journal,result in samples:
        sensitive.extend([row["id"].encode(),journal["buffer"],result["buffer"]])
    markers=sensitive+[b64encode(v)[:32] for v in sensitive]
    leaks=[]
    def inspect(request):
        if any(key in request.url.encode()+(request.post_data_buffer or b"") for key in markers):
            leaks.append(True)
    p.on("request",inspect)

    def pick(label,*files):
        with p.expect_file_chooser() as dialog:
            ui.tap(label,area)
        dialog.value.set_files(list(files))

    def private():
        assert all(v not in area.inner_text().encode() for v in [question,reply,b"private arguments",
            *(row["id"].encode() for row,_,_ in samples)])
        assert not leaks

    pick("选择会话原件",denied[1],answered[2])
    expect(area).to_contain_text("缺结果原件")
    expect(area).to_contain_text("缺消息日志")
    expect(area).to_contain_text("缺原件 2 条")
    expect(area).to_contain_text("0 个成员有回复")
    expect(area).not_to_contain_text(reply_digest)
    private()
    area.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("missing")
    pick("继续加入原件",denied[2],answered[1])
    expect(area).to_contain_text("同一提问有 1 个成员，1 个成员有回复")
    expect(area).to_contain_text("有回复 1 条 · 未回复 1 条 · 缺原件 0 条 · 待核对 0 条")
    expect(area).to_contain_text("单问 · 本机模型")
    expect(area).to_contain_text(reply_digest)
    pick("继续加入原件",answered[1],answered[2])
    expect(area).to_contain_text("已忽略 2 条重复记录")
    expect(area.locator("li")).to_have_count(2)
    private()
    def locate(text):
        pick("用提问原文定位",dict(name="question.txt",mimeType="text/plain",buffer=text))
    locate(question+b"\n")
    expect(area).to_contain_text("没有与该原件一致的提问")
    expect(area.locator("li")).to_have_count(0)
    locate(question)
    expect(area).to_contain_text("提问原件摘要一致")
    assert area.locator("code").all_text_contents()==[digest,reply_digest]
    private()
    area.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("matched")
    title.click()
    title.click()
    expect(ui.btn("选择会话原件",area)).to_be_visible()
    expect(area.locator("code")).to_have_count(0)
    pick("选择会话原件",answered[1],answered[2])
    expect(area).to_contain_text(reply_digest)
    pick("继续加入原件",dict(denied[2],name=answered[2]["name"]))
    expect(area).to_contain_text("本次记录已清除")
    expect(area.locator("li")).to_have_count(0)
    pick("选择会话原件",answered[1])
    expect(area).to_contain_text("缺结果原件")
    ui.tap("清除本次核对",area)
    expect(area.locator("code")).to_have_count(0)
    private()
    p.remove_listener("request",inspect)
    assert ui.row["posts"].count("dialogue/snapshots")==ui.row["posts"].count("channel-desk/decide")==0
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    for root,digests in zip(ui.crew_results,TRIALS,strict=True):
        _sample(root,digests)
    ui.row.update(members=1,answered=1,missingBefore=2,duplicatesIgnored=2,cleared=True,uploaded=False)
