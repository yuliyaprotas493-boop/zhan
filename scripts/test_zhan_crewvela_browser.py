"""Run one real isolated pair from V9 and re-read it after restart. New synthetic owners only."""
import argparse
from contextlib import contextmanager, nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import traceback
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_zhan_organization_browser import Controls, LINK

TEXT = "读书会购书预算120元，每本25元买4本，一句话说明结余和是否超支。"


@contextmanager
def launch(args, home, env, row):
    cmd = [args.app,"start","--link"]
    if row["phase"] != "disabled":
        cmd.extend(["--chat-engine",args.engine,"--chat-alternate",args.alternate,
                    "--crew-local",*args.crew_local,"--crew-calls","3" if args.followup else "2"])
    master, slave = pty.openpty()
    try:
        with os.fdopen(slave, "wb") as target:
            proc = subprocess.Popen(cmd, cwd=home, env=env, stdin=subprocess.DEVNULL,
                                    stdout=target, stderr=subprocess.DEVNULL)
        try:
            pending = b""
            started = monotonic()
            while proc.poll() is None:
                deadline = started + 300 - monotonic()
                if deadline <= 0 or not select.select([master], [], [], deadline)[0]:
                    raise TimeoutError("本机启动超时")
                lines = (pending + os.read(master,4096)).split(b"\n")
                pending = lines.pop()
                for line in lines:
                    if LINK.fullmatch(line.strip()):
                        row["launchSeconds"] = round(monotonic()-started, 2)
                        yield line.strip().decode()
                        return
            raise RuntimeError("启动中断")
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            proc.wait(timeout=60)
            row["exit"] = proc.returncode
    finally:
        os.close(master)


def exercise(ui, expected, follow=False, handoff=False):
    cap = 3 if follow else 2
    from playwright.sync_api import expect
    p = ui.p
    writes=[]
    def board(request):
        if request.method=="POST" and request.url.endswith("/dialogue/board") and request.post_data_json.get("change"):
            writes.append(True)
    if handoff and ui.row["phase"]!="disabled":
        p.on("request",board)
        if ui.fresh:
            ui.start_chat()
            ui.inp.fill("核对本机群答里的预算")
            ui.tap("存为本机笔记")
            expect(ui.log).to_contain_text("核对本机群答里的预算",timeout=20000)
            ui.leave()
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("频道任务")
    p.locator(".drawer-results").get_by_text("频道任务",exact=True).click()
    desk = p.get_by_role("region",name="频道记录")
    title = desk.locator("summary").filter(has_text="本机顺序群答")
    title.click()
    area = desk.locator(".crew-pair")
    original = ui.api("dialogue/crew")
    assert original["liveDispatch"] is False and original["actionAllowed"] is False

    def post(body):
        return p.evaluate("""async body => {
          const response=await fetch('/api/stage-e/dialogue/crew',{method:'POST',cache:'no-store',
            headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
          return [response.status,await response.json()];
        }""",body)

    if ui.row["phase"] == "disabled":
        expect(area).to_contain_text("本机群答未启用")
        assert not original["enabled"] and not original["limit"]
        expect(area.get_by_label("本机群答问题")).to_have_count(0)
        assert post(dict(op="start",requestId=str(uuid4()),revision=original["revision"],
                         choice="group",text=TEXT,maxCalls=2))[0] == 409
        ui.shot("disabled")
        area.locator("summary").filter(has_text="不用模型也能核算预算").click()
        field=area.get_by_label("本机核算问题",exact=True)
        field.fill(TEXT)
        ui.tap("只在本机算，不用模型",area)
        expect(area).to_contain_text("支出 100 元，结余 20 元。120 − 4 × 25 = 20 元。")
        area.get_by_role("status").filter(has_text="未消耗群答").scroll_into_view_if_needed()
        ui.shot("no-client-calculation")
        field.fill(TEXT.replace("每本","每件"))
        expect(area).not_to_contain_text("结余 20 元")
        ui.tap("只在本机算，不用模型",area)
        expect(area).to_contain_text("单位不一致时无法判断")
        assert ui.api("dialogue/crew")==original
        ui.row.update(calculationWithoutModel=True,ambiguousDeclined=True,executions=0)
        return
    if ui.fresh:
        assert original["limit"] == cap and original["remaining"] == cap and not original["items"]
        draft = area.get_by_label("本机群答问题")
        draft.fill(TEXT)
        ui.tap("只在本机算，不用模型",area)
        expect(area).to_contain_text("支出 100 元，结余 20 元。")
        assert ui.api("dialogue/crew")==original
        ui.row.update(verifiedBeforeDispatch=True)
        area.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
        ui.shot("ready")
        with p.expect_request(lambda r:r.method=="POST" and r.url.endswith("/dialogue/crew")) as sent:
            ui.tap("授权 2 次本机回复", area)
        body = sent.value.post_data_json
        expect(area).to_contain_text("等待本机答复")
        expect(area).to_contain_text("预留 2 次")
        ui.shot("running")
        status, replay = post(body)
        assert status == 200 and len(replay["items"]) == 1 and replay["reserved"] == 2
        assert post(dict(body,requestId=str(uuid4())))[0] == 409
        assert post(dict(body,text="另一件事"))[0] == 409
        ui.row["sameRequestOnce"] = True
        title.click()
        expect(area.get_by_role("button",name=TEXT,exact=True)).to_have_count(0)
        title.click()
        expect(area).to_contain_text("预留 2 次")
        row=area.get_by_role("button",name=TEXT,exact=True)
        if row.get_attribute("aria-expanded")!="true":
            row.click()
        expect(row).to_have_attribute("aria-expanded","true")
        expect(area).to_contain_text(re.compile("已收到回复|结果还不清楚|暂时无法核对|暂时读不到"),timeout=1_040_000)
        expect(area).to_contain_text("已收到回复",timeout=2000)
    else:
        area.get_by_role("button",name=TEXT,exact=True).click()
    final = ui.api("dialogue/crew")
    item = final["items"][-1]
    assert item["state"] == "answered" and item["text"] == TEXT and item["calls"] == 2
    assert [a["client"] for a in item["answers"]] == ["OpenCode","Codex"]
    assert len(set(a["model"] for a in item["answers"])) == 2
    ui.tap("查看详情",area)
    detail = p.get_by_role("dialog",name="本机群答详情")
    expect(detail).to_contain_text(TEXT)
    for answer in item["answers"]:
        label = detail.get_by_role("region",name=answer["client"]+" 的答复")
        expect(label).to_contain_text(answer["text"])
        assert answer["requestDigest"] == sha256(TEXT.encode()).hexdigest()
        assert answer["replyDigest"] == sha256(answer["text"].encode()).hexdigest()
        usage = answer["usage"]
        assert 0 < usage["completion"] <= 64 and usage["total"] == usage["prompt"]+usage["completion"]
    expect(detail).to_contain_text("120 − 4 × 25 = 20 元")
    ui.row["arithmetic"] = item["checks"]
    ui.shot("answered")
    if follow and ui.fresh:
        ui.tap("继续问 Codex", detail)
        quote = area.get_by_label("回复摘录")
        form = area.get_by_role("region",name="引用原答")
        expect(quote).to_have_value(item["answers"][1]["text"])
        quote.fill("并非原文")
        submit = form.get_by_role("button",name="授权 1 次本机回复")
        expect(submit).to_be_disabled()
        title.click()
        title.click()
        expect(quote).to_have_value("并非原文")
        expect(submit).to_be_disabled()
        ui.tap("取消引用",form)
        if row.get_attribute("aria-expanded")!="true":
            row.click()
        ui.tap("查看详情",area)
        ui.tap("请 OpenCode 核对", detail)
        expect(form).to_contain_text("本机复算120−4×25=20元")
        asked = form.locator("bdi").inner_text()
        citation = dict(client="Codex",question=TEXT,quote=item["answers"][1]["text"],
                        requestId=item["requestId"],replyDigest=item["answers"][1]["replyDigest"])
        assert asked.startswith(f'问「{TEXT}」答「{citation["quote"]}」。')
        assert "复算" in asked and len(asked) <= 80
        # The two replies could be identical. A changed source digest
        # must still be rejected before the next call can be reserved.
        wrong = dict(op="start",requestId=str(uuid4()),revision=final["revision"],choice="opencode",maxCalls=1,
                     text=asked,citation=dict(citation,replyDigest="0"*64))
        assert post(wrong)[0]==409 and ui.api("dialogue/crew")==final
        ui.row["unverifiedQuoteRejected"] = True
        ui.shot("quote")
        with p.expect_request(lambda r:r.method=="POST" and r.url.endswith("/dialogue/crew")) as outbound:
            submit.click()
        issued=outbound.value.post_data_json
        assert issued["citation"]==citation and issued["text"]==asked and issued["choice"]=="opencode"
        expect(area).to_contain_text("预留 1 次")
        assert post(issued)[0] == 200
        expect(area).to_contain_text(re.compile("已收到回复|结果还不清楚|暂时无法核对|暂时读不到"),timeout=570000)
        expect(area).to_contain_text("已收到回复",timeout=2000)
        final=ui.api("dialogue/crew")
    else:
        detail.locator("h3").dblclick()
    expect(detail).to_have_count(0)
    expect(area).to_contain_text("已达上限")
    assert final["used"] == final["limit"] == cap and not final["reserved"] and not final["remaining"]
    assert post(dict(op="start", requestId=str(uuid4()), revision=final["revision"],
                     text="还可提问吗", choice="codex", maxCalls=1))[0] == 409
    if follow:
        newest, parent = final["items"]
        assert parent==item and newest["state"]=="answered" and newest["calls"]==1
        assert newest["citation"]["requestId"]==parent["requestId"]
        assert newest["citation"]["replyDigest"]==parent["answers"][1]["replyDigest"]
        assert newest["citation"]["client"]=="Codex" and newest["choice"]=="opencode"
        answer,=newest["answers"]
        assert answer["requestDigest"]==sha256(newest["text"].encode()).hexdigest()
        assert answer["replyDigest"]==sha256(answer["text"].encode()).hexdigest()
        if not ui.fresh:
            area.get_by_role("button",name=newest["text"],exact=True).click()
        ui.tap("查看详情",area)
        expect(detail).to_contain_text("已核对 Codex 的原问和回复摘录")
        expect(detail).to_contain_text(answer["text"])
        ui.row.update(followup=newest,originalUnchanged=True)
        ui.shot("checked")
        ui.tap("查看被引用的问答",detail)
        expect(detail.locator("h3")).to_have_text(TEXT)
        expect(detail).to_contain_text(parent["answers"][1]["text"])
        ui.row["backToSource"] = True
        detail.locator("h3").dblclick()
        expect(detail).to_have_count(0)
    if expected:
        assert expected==final["items"]
    ui.shot("settled")
    if handoff:
        selected=final["items"][0]
        row=area.get_by_role("button",name=selected["text"],exact=True)
        if row.get_attribute("aria-expanded")!="true":
            row.click()
        ui.tap("查看详情",area)
        actual=selected["answers"][0]
        group=detail.get_by_role("region",name=actual["client"]+" 的答复")
        group.get_by_text("把这条回复记为待办",exact=True).click()
        group.get_by_label("放到哪个话题").select_option(index=1)
        ui.tap("填入待办草稿",group)
        if ui.fresh:
            field=ui.dialog.get_by_role("textbox",name="待办内容")
            expect(field).to_have_value(re.compile(re.escape(actual["text"])),timeout=20000)
            value=field.input_value()
            assert selected["text"] in value and actual["replyDigest"][:12] in value
            assert not writes
            ui.shot("reply-draft")
            ui.tap("保存待办",ui.dialog)
            expect(field).to_have_count(0,timeout=20000)
            assert len(writes)==1
            ui.shot("reply-saved")
        else:
            expect(group).to_contain_text("已有此待办",timeout=20000)
            assert not writes
            ui.shot("reply-duplicate")
            detail.locator("h3").dblclick()
        ui.row.update(todoWrites=len(writes),todoFromReceipt=True)
    assert ui.api("dialogue/crew") == final
    ui.row.update(replies=item["answers"], journalDigest=item["journalDigest"],elapsedMs=item["elapsedMs"],
                  used=final["used"], reserved=final["reserved"], exhausted=True, restartMatched=bool(expected))
    return final["items"]


def run(args, result):
    from playwright.sync_api import sync_playwright
    if args.retain_test_home:
        args.retain_test_home.mkdir(mode=0o700)
    with (nullcontext(str(args.retain_test_home)) if args.retain_test_home else TemporaryDirectory()) as tmp:
        home = Path(tmp)
        env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=tmp, TMPDIR=tmp, XDG_DATA_HOME=str(home/"data"))
        pkg = json.loads(subprocess.check_output([args.app,"check"], env=env, cwd=home,
                                               stderr=subprocess.DEVNULL, timeout=180))
        result["package"] = {k:pkg[k] for k in ("mode","revision","manifestSha256","files")}
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium",env=env,
                                         args=["--disable-background-networking"])
            result["chromium"] = browser.version
            expected = None
            try:
                for phase,width in [("disabled",390),("fresh",390),("restart",1280)]:
                    if args.disabled_only and phase != "disabled":
                        continue
                    dest = args.output/phase
                    dest.mkdir(mode=0o700)
                    row = dict(phase=phase,width=width,shots=[],posts=[],errors=[],blocked=[])
                    result["runs"].append(row)
                    with launch(args,home,env,row) as url:
                        ctx = browser.new_context(service_workers="block",locale="zh-CN",timezone_id="Asia/Shanghai",
                                                  viewport=dict(width=width,height=844),is_mobile=width<880,has_touch=width<880)
                        try:
                            ui = Controls(ctx,url,home,dest,row,"crewresults")
                            ui.allowed.add("dialogue/crew")
                            if args.handoff:
                                ui.allowed.add("dialogue/board")
                            ui.start(url)
                            expected = exercise(ui,expected,args.followup,args.handoff)
                            ui.finish(False)
                            assert not row["errors"] and not row["blocked"]
                        finally:
                            ctx.close()
                    assert row["exit"] == 0
            finally:
                browser.close()


def main():
    os.umask(0o077)
    for name in ("PWDEBUG","DEBUG"):
        os.environ.pop(name,None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--engine",type=Path)
    parser.add_argument("--alternate",type=Path)
    parser.add_argument("--crew-local",type=Path,nargs=3)
    parser.add_argument("--retain-test-home",type=Path,help="新建私有目录，仅供本人复核合成数据")
    parser.add_argument("--disabled-only",action="store_true")
    parser.add_argument("--handoff",action="store_true",help="点选一份原答作为话题待办，保存一次，重启后验去重")
    parser.add_argument("--followup",action="store_true",help="另授权一次原答接力，共三次本机回复")
    args = parser.parse_args()
    if (not __debug__ or not args.app.is_absolute() or not args.output.is_absolute()
            or args.retain_test_home and not args.retain_test_home.is_absolute()
            or not args.disabled_only and not (args.engine and args.alternate and args.crew_local)):
        parser.error("请核对新目录、安装包及两套引擎和三份可信官方原件。")
    args.output.mkdir(mode=0o700)
    result = dict(case="crewvela",runs=[],passed=False)
    try:
        run(args,result)
        result["passed"] = True
    except (Exception,KeyboardInterrupt) as error:
        sites = [f"{frame.name}@{frame.lineno}" for frame in traceback.extract_tb(error.__traceback__)
                 if Path(frame.filename).parent==Path(__file__).parent]
        result["failure"] = dict(type=type(error).__name__,locations=sites)
        print(result["failure"],file=sys.stderr)
    (args.output/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
