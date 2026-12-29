"""Genuine receiver and Chromium. Inputs are private synthetic events, never commands."""
import json
import os
import re
import subprocess
import sys
import time
from playwright.sync_api import expect


def check_reminder(ui, area):
    area.get_by_text("飞书提醒",exact=True).click()
    files=[]
    for i in (1,2):
        with ui.p.expect_download() as fetch:
            ui.tap("下载提醒文件",area)
        record=ui.home/("download-"+str(i)+".json")
        fetch.value.save_as(record)
        data=json.loads(record.read_text())
        assert set(data)=={"schema","kind","id","issuedAt","expiresAt"}
        assert data["schema"]=="zhan.feishu-reminder/v1" and data["kind"]=="approval"
        assert data["expiresAt"]==data["issuedAt"]+300 and re.fullmatch("[0-9a-f]{64}",data["id"])
        files.append(data)
    assert files[0]["id"]==files[1]["id"]
    state=ui.home/"reminders"
    state.mkdir(mode=0o700,exist_ok=True)
    cli=ui.app.parent/"tools/zhan_feishu_reminder.py"
    result=subprocess.run([sys.executable,"-IB",cli,"--reminder",record,"--state",state],
                          capture_output=True,timeout=25,env=dict(PATH=os.defpath,HOME=str(ui.home)))
    assert result.returncode==0 and json.loads(result.stdout)["status"]=="unbound"
    assert not list(state.iterdir())
    ui.row["reminder"]=dict(sameEvent=True,offline="unbound",written=0,ttlSeconds=300)
    expect(area).to_contain_text("未发送到飞书")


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
        check_reminder(ui,area)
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
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.communicate(timeout=15)
