"""Genuine receiver and Chromium. Inputs are private synthetic events, never commands."""
import json
import os
import re
import subprocess
import sys
import time
from playwright.sync_api import expect


def check_reminder(ui, area, pending):
    area.get_by_text("飞书提醒",exact=True).click()
    expect(area).to_contain_text("不超过审批截止时间")
    expect(area).to_contain_text("--status")
    files=[]
    for i in (1,2):
        with ui.p.expect_download() as fetch:
            ui.tap("下载提醒文件",area)
        record=ui.home/("download-"+str(i)+".json")
        fetch.value.save_as(record)
        data=json.loads(record.read_text())
        assert set(data)=={"schema","kind","id","issuedAt","expiresAt"}
        assert data["schema"]=="zhan.feishu-reminder/v1" and data["kind"]=="approval"
        assert pending["createdAtMs"]//1000 <= data["issuedAt"] < data["expiresAt"]
        assert data["expiresAt"]==min(pending["expiresAtMs"]//1000,data["issuedAt"]+300)
        assert data["expiresAt"]*1000<=pending["expiresAtMs"] and re.fullmatch("[0-9a-f]{64}",data["id"])
        files.append(data)
    assert files[0]["id"]==files[1]["id"]
    state=ui.home/"reminders"
    state.mkdir(mode=0o700,exist_ok=True)
    cli=ui.app.parent/"tools/zhan_feishu_reminder.py"
    for args,expected in (([],"unbound"),(["--status"],"unknown")):
        result=subprocess.run([sys.executable,"-IB",cli,"--reminder",record,"--state",state,*args],
                              capture_output=True,timeout=25,env=dict(PATH=os.defpath,HOME=str(ui.home)))
        assert result.returncode==0 and json.loads(result.stdout)["status"]==expected
    # Compare the installed helper's unsigned, offline projection to
    # this specific approval. Never contact a tenant or issue a reminder.
    projection=ui.home/("local-status-"+ui.row["phase"]+".json")
    status=subprocess.run([sys.executable,"-IB",cli,"--reminder",record,"--state",state,
                           "--status","--report",projection], capture_output=True,timeout=20,
                          env=dict(PATH=os.defpath,HOME=str(ui.home)))
    assert status.returncode==0 and json.loads(status.stdout)["status"]=="unknown"
    assert projection.read_bytes()==status.stdout and data["id"].encode() not in status.stdout
    area.get_by_text("核对提醒记录",exact=True).click()
    def compare(path):
        with ui.p.expect_file_chooser() as picked:
            ui.tap("选入提醒记录",area)
        picked.value.set_files(path)
    compare(record)
    expect(area).to_contain_text("无法核对此提醒")
    if not ui.fresh:
        compare(ui.home/"local-status-fresh.json")
        expect(area).to_contain_text("无法核对此提醒")
    compare(projection)
    expect(area).to_contain_text("没有可核对的发送结果")
    ui.row["reminderReceipt"]="unknown"
    assert not list(state.iterdir())
    assert data["expiresAt"]-data["issuedAt"]<=240
    ui.row["reminder"]=dict(sameEvent=True,offline="unbound",written=0,localStatus="unknown",
                            ttlSeconds=data["expiresAt"]-data["issuedAt"],
                            beforeApprovalExpiryMs=pending["expiresAtMs"]-data["expiresAt"]*1000)
    expect(area).to_contain_text("未发送到飞书")


def check_approval_audit(ui, box, status, marker):
    p=ui.p
    def audit(response):
        return response.url.endswith("/dialogue/audit") and response.request.method=="POST"
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("事件流与记忆审计")
    p.locator(".drawer-results").get_by_text("事件流与记忆审计",exact=True).click()
    timeline=p.locator(".room-activity .member-audit")
    expect(timeline).to_have_js_property("open",True)
    lines=timeline.locator(".ma-event")
    count=3*len(status["rows"])
    expect(lines).to_have_count(count,timeout=30000)
    with p.expect_response(lambda r:audit(r) and r.request.post_data_json=={"kind":"approval"}) as event:
        timeline.get_by_label("审计类型").select_option("approval")
    result=event.value.json()
    assert result["actionAllowed"] is False and result["inbox"] and not result["partial"]
    assert result["next"] is None and len(result["rows"])==count
    assert all(row["kind"]=="approval" and row["source"]=="inbox" and not row["others"]
               and row["actor"] is row["room"] is row["turn"] is row["topic"] is None for row in result["rows"])
    assert marker not in str(result) and not any(r["id"] in str(result) for r in status["rows"])
    # Compare to the receiver's actual clocks again after the app restart.
    for path in (box/"done").glob("*.json"):
        done=json.loads(path.read_text())
        name={"codex":"Codex","gemini":"Gemini"}[done["agent"]]
        records=[r for r in result["rows"] if r["title"].startswith(name+" · ")]
        assert [(r["at"],r["by"],r["cursor"][1]) for r in records]==[
            (done["settledAtMs"],"system",16),(done["decision"]["sentAtMs"],"owner",15),
            (done["createdAtMs"],"system",14)]
        assert len({r["cursor"][2] for r in records})==1
        for private in (done["id"],done["decision"]["source"],"sessionId","toolName","decisionFile"):
            assert private not in str(result)
    expect(lines).to_have_count(count)
    expect(lines.first).to_contain_text("核对拒绝回执")
    expect(lines.nth(1)).to_contain_text("写入拒绝决定")
    expect(lines.nth(2)).to_contain_text("收到审批申请")
    lines.first.locator("summary").click()
    expect(lines.first).to_contain_text("插件已归档这次拒绝")
    assert marker not in timeline.text_content()
    ui.shot("approval-audit")
    with p.expect_response(lambda r:audit(r) and r.request.post_data_json.get("actor")) as filtered:
        timeline.get_by_label("审计成员").select_option(index=1)
    assert filtered.value.json()["rows"]==[]
    expect(timeline).to_contain_text("当前范围没有可显示的记录")
    expect(lines).to_have_count(0)
    assert ui.row["posts"].count("dialogue/approvals")==1
    ui.row.update(approvalEvents=count,verifiedClocks=True,globalOnly=True)


def approvals(ui):
    box=ui.home/"data/zhan/personal/desk/private/approval-inbox"
    assert box.is_dir() and box.is_relative_to(ui.home)
    env=dict(HOME=str(ui.home),TMPDIR=str(ui.home),CONSOLE_DATA_DIR=str(ui.home),
             CONSOLE_HOOK_INBOX=str(box),CONSOLE_HOOK_HOLD_SEC="240",PATH=os.defpath)
    agent="codex" if ui.fresh else "gemini"
    name="Codex" if ui.fresh else "Gemini"
    marker="synthetic-private-inbox-DONTDISPLAY"
    payload=dict(hook_event_name="PermissionRequest" if ui.fresh else "BeforeTool",session_id="fixture",
                 tool_name="Bash" if ui.fresh else "run_shell_command",tool_input={"command":marker})
    receiver=ui.app.parent/"tools/hook_receiver.py"
    proc=subprocess.Popen([sys.executable,"-IB",receiver,agent],env=env,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,cwd=ui.home)
    try:
        proc.stdin.write(json.dumps(payload))
        proc.stdin.close()
        proc.stdin=None
        p=ui.p
        entry=p.get_by_role("button",name=re.compile(r"待你决定 · 1"))
        expect(entry).to_be_visible(timeout=100000)
        entry.click()
        area=p.get_by_role("region",name="本机插件收件箱")
        current=area.locator("summary").filter(has_text=name+" · 权限申请")
        expect(current).to_be_visible(timeout=45000)
        page=ui.api("dialogue/approvals")
        assert page["enabled"] is True and page["liveDispatch"] is False
        assert not page["incomplete"] and not page["truncated"] and marker not in json.dumps(page)
        assert [r["state"] for r in page["rows"]]==(["pending"] if ui.fresh else ["pending","archived"])
        if not ui.fresh:
            area.get_by_text(re.compile("^回执与其他事项")).click()
            expect(area).to_contain_text("Codex · 权限申请")
            expect(area).to_contain_text("插件已归档拒绝")
        current.click()
        assert marker not in p.locator("body").inner_text()
        check_reminder(ui,area,page["rows"][0])
        ui.shot("request")
        ui.tap("拒绝本次申请",area)
        out,_=proc.communicate(timeout=55)
        assert proc.returncode==0
        record=json.loads(out)
        answer=record["hookSpecificOutput"]["decision"]["behavior"] if ui.fresh else record["decision"]
        assert answer=="deny"
        expect(ui.btn("拒绝本次申请",area)).to_have_count(0,timeout=20000)
        history=area.locator("details").filter(has=p.locator("summary").filter(has_text="回执与其他事项")).first
        expect(history).to_be_visible(timeout=30000)
        if not history.evaluate("e=>e.open"):
            history.locator("summary").first.click()
        expect(history.locator("summary").filter(has_text=name+" · 权限申请")).to_contain_text("插件已归档拒绝",timeout=46000)
        status=ui.api("dialogue/approvals")
        assert not status["incomplete"] and all(r["state"]=="archived" for r in status["rows"])
        assert len(list((box/"decisions").glob("*.json")))==len(status["rows"])==(1 if ui.fresh else 2)
        assert not list((box/"pending").glob("*.json"))
        assert ui.api("dialogue/attention")["approvals"]==0
        assert ui.row["posts"].count("dialogue/approvals")==1
        ui.row.update(plugin=agent,callback=answer,archived=len(status["rows"]),synthetic=True)
        ui.shot("record")
        check_approval_audit(ui,box,status,marker)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.communicate(timeout=15)
