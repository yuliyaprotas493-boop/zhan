"""Read two isolated synthetic CrewVela originals. No provider or model is launched."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"scripts"),str(ROOT/"backend")]

from test_zhan_crewvela_browser import Controls, TEXT, launch
from zhan_acp_local import _file
from stage_e.crewvela_pair import verify
from stage_e.legacy_source import _document


def attachment(name, contents):
    return dict(name=name,mimeType="text/plain",buffer=contents.encode())


def originals(path, limit):
    with ExitStack() as stack:
        raw = _file(stack,path,question=True).read(262145)
    assert len(raw)<=262144
    data = _document(raw)
    receipt = verify(data,TEXT,"group",limit)
    result = [attachment("messages.jsonl",data["journal"])]
    for entry in data["entries"]:
        native = json.loads(entry["result"])
        result.append(attachment(native["id"]+".json",entry["result"]))
    return result, receipt


def denied_steps():
    # Separate synthetic, unsent records only. Never present a fixture as delivery.
    steps = [
        ("qoder-cn","handoff-draft","交接初稿",{}),
        ("gemini","handoff-review","交接复核",dict(handoff_from="qoder-cn")),
        ("qoder-cn","handoff-revise","交接修订",dict(handoff_review_by="gemini")),
        ("claude-code","template","模板提问",{}),
        ("minimax-mcode","queue-bridge","队列问答",dict(queue_id="private-id",queue_from="private-origin")),
    ]
    records, files, expected = [],[],[]
    for index,(member,kind,method,info) in enumerate(steps):
        message = f"未派发的合成测试第{index+1}步"
        row = dict(id=f"20260101-000000-{index:06x}",member=member,kind=kind,ts="2026-01-01T00:00:00+08:00",
                   message=message,dispatchStarted=False,ok=False,reply="",exit=None,**info)
        records.append(json.dumps(row,ensure_ascii=False))
        files.append(attachment(row["id"]+".json",json.dumps(row,ensure_ascii=False,indent=2)))
        expected.append((message,method))
    return [attachment("messages.jsonl","\n".join(records)+"\n"),*files],expected


def check(ui, denied, success, replies):
    from playwright.sync_api import expect
    p = ui.p
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("频道任务")
    p.locator(".drawer-results").get_by_text("频道任务",exact=True).click()
    area = p.locator("details").filter(has=p.locator("summary").filter(has_text="CrewVela 原件核对"))
    title = area.locator("summary")
    title.click()
    files, expected = denied_steps()
    texts = [TEXT, "private-origin", "private-id", *(a["text"] for a in replies), *(m for m,_ in expected)]
    marks = [s.encode() for s in [*texts,*(r["replyDigest"] for r in replies),replies[0]["requestDigest"]]]
    marks.extend(f["buffer"] for f in [*denied,*success,*files])
    leaks = []
    def observe(request):
        if any(b in request.url.encode()+(request.post_data_buffer or b"") for b in marks):
            leaks.append(True)
    p.on("request",observe)

    def private():
        visible = area.inner_text()
        assert not leaks and all(s not in visible for s in texts)

    def pick(label, scope, *selected):
        with p.expect_file_chooser() as dialog:
            ui.tap(label,scope)
        dialog.value.set_files(list(selected))

    def centered(scope, name):
        scope.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
        ui.shot(name)
        private()

    pick("选择会话原件",area,*denied,*success)
    expect(area).to_contain_text("有回复 2 条 · 未回复 2 条")
    expect(area.get_by_role("button",name="用回复原文核对")).to_have_count(2)
    for reply,other in (replies,replies[::-1]):
        match = area.locator("li").filter(has_text=reply["replyDigest"])
        expect(match).to_contain_text(reply["client"])
        expect(match).to_contain_text("顺序群答 · 本机模型")
        def compare(text):
            pick("用回复原文核对",match,attachment("reply.txt",text))
        for text in (other["text"],reply["text"]+"\n","\ufeff"+reply["text"]):
            compare(text)
            expect(match).to_contain_text("与此条回复不符")
        centered(match,reply["client"]+"-different")
        compare(reply["text"])
        expect(match).to_contain_text("回复原文摘要一致")
        centered(match,reply["client"]+"-same")
        compare("")
        expect(match).to_contain_text("无法核对")
        expect(match).not_to_contain_text("回复原文摘要一致")
    area.get_by_label("按 CrewVela 成员筛选").select_option("Codex")
    expect(area.get_by_role("button",name="用回复原文核对")).to_have_count(1)
    ui.tap("清除本次核对",area)
    expect(area.locator("code")).to_have_count(0)
    pick("选择会话原件",area,*files)
    for question,method in expected:
        pick("用提问原文定位",area,attachment("message.txt",question))
        expect(area).to_contain_text("提问原件摘要一致")
        expect(area.locator("li")).to_have_count(1)
        expect(area.locator("li")).to_contain_text(method+" · 未发出")
        expect(area.get_by_role("button",name="用回复原文核对")).to_have_count(0)
        if method.startswith("交接"):
            expect(area).to_contain_text("无法据此认定交接已完成")
        if method=="队列问答":
            expect(area).to_contain_text("不代表已经送达")
        private()
    centered(area,"unsent-queue-fixture")
    title.click()
    expect(area).not_to_have_attribute("open","")
    title.click()
    expect(area.get_by_role("button",name="选择会话原件")).to_be_visible()
    expect(area.locator("code")).to_have_count(0)
    private()
    p.remove_listener("request",observe)
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    assert "dialogue/crew" not in ui.row["posts"] and "dialogue/snapshots" not in ui.row["posts"]
    ui.row.update(realReplies=2,realDenied=2,fixturesUnsent=len(expected),cleared=True,leaks=len(leaks))


def run(args, result):
    from playwright.sync_api import sync_playwright
    denied,_ = originals(args.denied,0)
    success,receipt = originals(args.answered,2)
    assert len({r["replyDigest"] for r in receipt["answers"]})==2
    result["journalDigest"] = receipt["journalDigest"]
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = dict(PATH=os.defpath,LANG="C.UTF-8",HOME=tmp,TMPDIR=tmp,XDG_DATA_HOME=str(home/"data"))
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",env=env,
                                     args=["--disable-background-networking"])
        try:
            for width in (390,1280):
                dest = args.output/str(width)
                dest.mkdir(mode=0o700)
                row = dict(phase="disabled",width=width,shots=[],posts=[],errors=[],blocked=[])
                result["runs"].append(row)
                with launch(args,home,env,row) as url:
                    ctx = browser.new_context(service_workers="block",locale="zh-CN",timezone_id="Asia/Shanghai",
                                              viewport=dict(width=width,height=844),is_mobile=width<880,has_touch=width<880)
                    try:
                        ui = Controls(ctx,url,home,dest,row,"crewresults")
                        ui.start(url)
                        check(ui,denied,success,receipt["answers"])
                        ui.finish(False)
                        assert not row["errors"] and not row["blocked"]
                    finally:
                        ctx.close()
                assert row["exit"]==0
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("app","output","denied","answered"):
        parser.add_argument("--"+field,type=Path,required=True)
    args = parser.parse_args()
    if not __debug__ or not all(p.is_absolute() for p in vars(args).values()):
        parser.error("请使用安装包、新输出目录和两次合成测试的 receipt.json 绝对路径。")
    os.umask(0o077)
    for name in ("PWDEBUG","DEBUG"):
        os.environ.pop(name,None)
    args.output.mkdir(mode=0o700)
    result = dict(case="crewvela-archive",runs=[],passed=False)
    try:
        run(args,result)
        result["passed"] = True
    except Exception as error:
        sites = [f"{f.name}@{f.lineno}" for f in traceback.extract_tb(error.__traceback__)
                 if Path(f.filename).parent==Path(__file__).parent]
        result["failure"] = dict(type=type(error).__name__,locations=sites)
        print(result["failure"],file=sys.stderr)
    (args.output/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    return int(not result["passed"])


if __name__=="__main__":
    raise SystemExit(main())
