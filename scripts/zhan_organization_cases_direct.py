"""Installed direct-inbox workflow. Synthetic identifiers and signed local deliveries only."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from playwright.sync_api import expect

_APP="cli_only_local_desk"
_CHAT="oc_only_local_desk"
_TITLE="校对工作室的交接手册"
_LOCAL="zhan.github-local-policy/v1"


def _install_event(app,home,env):
    """Exercise shipped commands and the pinned workerd. Never import the source queue."""
    import hmac
    from zhan_organization_cases_intakeflow import write
    target=home/"receipts"
    target.mkdir(mode=0o700)
    policy=home/"local.json"
    allowed=dict(schema=_LOCAL,repository="Example/qa",store=str(target),allowPull=True,
                 allowQueue=True,includeTitles=True,expiresAt=int(time.time())+1200,ttlSeconds=3600)
    write(policy,allowed)
    issue=dict(id=73,number=17,title=_TITLE,body="synthetic-private-body",
               html_url="https://github.com/Example/qa/issues/17",
               created_at=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat())
    raw=json.dumps(dict(repository={"full_name":"Example/qa"},action="opened",issue=issue),ensure_ascii=False)
    with TemporaryDirectory(dir=home) as tmp:
        folder=Path(tmp)
        key=secrets.token_hex(24)
        write(folder/"credential.json",dict(webhookSecret=key))
        signature="sha256="+hmac.new(key.encode(),raw.encode(),sha256).hexdigest()
        write(folder/"event.json",dict(raw=raw,event="issues",signature=signature))
        tool=app.parent/"tools"/"local_issue_intake.py"
        node_env=dict(env,PATH=os.environ["PATH"],NODE_PATH=os.environ.get("NODE_PATH",""))
        for _ in range(2):
            for tail in (["--receive",folder/"event.json"],["--pull-once"]):
                r=subprocess.run([sys.executable,"-IB",tool,"--policy",policy,
                                  "--credentials",folder/"credential.json",*tail],env=node_env,
                                  cwd=home,capture_output=True,timeout=50)
                assert r.returncode==0,(tail[0],r.returncode)
                assert not any(v.encode() in r.stdout+r.stderr for v in (key,signature,"Example/qa",str(home)))
    assert not folder.exists()


def connections(app,home,env,row):
    """Provide the test launcher two private mounts. The browser gets neither path nor credentials."""
    profile=home/"binding"
    if row["phase"]=="fresh":
        profile.mkdir(mode=0o700)
        _install_event(app,home,env)
    original=home/"receipts"/"github-received-v1.sqlite3"
    row["databaseBefore"]=sha256(original.read_bytes()).hexdigest()
    return ["--issue-policy",home/"local.json","--feishu-state",profile],dict(
        env,FEISHU_APP_ID=_APP,FEISHU_CHAT_ID=_CHAT)


def directinbox(ui):
    p=ui.p
    if ui.fresh:
        ui.start_chat()
        ui.inp.fill("核对直接收件")
        ui.tap("存为本机笔记")
        expect(ui.log).to_contain_text("核对直接收件",timeout=20000)
        ui.leave()
    area=p.locator(".external-intake")
    writes=[]
    requests=[]
    def observe(request):
        if request.method=="POST":
            if request.url.endswith("/dialogue/board") and request.post_data_json.get("change"):
                writes.append(True)
            if request.url.endswith(("/dialogue/issues","/dialogue/feishu")):
                requests.append(request.post_data_json)
    p.on("request",observe)
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("外部工单")
    p.locator(".drawer-results").get_by_text("外部工单",exact=True).first.click()
    if not area.evaluate("el=>el.open"):
        area.locator("summary").first.click()
    assert not requests
    area.locator("summary").filter(has_text="飞书绑定与撤销").click()
    manage=area.get_by_role("region",name="管理本机飞书登记")
    ui.tap("查看本机登记",manage)
    expected=sha256(_CHAT.encode()).hexdigest()[:12]
    if ui.fresh:
        expect(manage).to_contain_text("还没有本机登记",timeout=15000)
        tag=manage.get_by_label("目标群标签",exact=True)
        minutes=manage.get_by_label("本次登记时长（分钟）")
        register=ui.btn("仅在本机登记",manage)
        minutes.fill("30")
        tag.fill("f"*12)
        expect(manage).to_contain_text("与预选群不一致")
        expect(register).to_be_disabled()
        tag.fill(expected)
        minutes.fill("1441")
        expect(register).to_be_disabled()
        minutes.fill("30")
        expect(register).to_be_enabled()
        with p.expect_response(lambda r:r.url.endswith("/dialogue/feishu") and
                               r.request.post_data_json.get("action")=="prepare") as reply:
            ui.tap("仅在本机登记",manage)
        record=reply.value.json()["record"]
        assert record["status"]=="pending" and record["expiresAt"]-record["preparedAt"]==1800
        ui.row["mismatchAndLongTermBlocked"]=True
    expect(manage).to_contain_text("尚未联网核验",timeout=20000)
    expect(manage).to_contain_text(expected)
    if not ui.fresh:
        ui.tap("撤销这份本机登记",manage)
        expect(manage).to_contain_text("本机已撤销")
    manage.scroll_into_view_if_needed()
    ui.shot("registered" if ui.fresh else "revoked")
    result=subprocess.run([sys.executable,"-IB",ui.app.parent/"tools/zhan_feishu_reminder.py",
                           "--state",ui.home/"binding","--binding-status"],env=dict(PATH=os.defpath,LANG="C.UTF-8"),
                           cwd=ui.home,capture_output=True,timeout=10,check=True)
    check=json.loads(result.stdout)
    assert check["chatTag"]==expected and check["status"]==("pending" if ui.fresh else "revoked")
    assert check["verifiedAt"] is None
    ui.row.update(binding=check["status"],externalMessages=0,verifiedByCLI=True)
    area.locator("summary").filter(has_text="飞书绑定与撤销").click()
    desk=area.get_by_role("region",name="直读本机工单")
    ui.tap("查看本机工单收件库",desk)
    expect(desk).to_contain_text(_TITLE,timeout=20000)
    expect(desk).to_contain_text("收到投递 2 次，队列确认 2 次")
    expect(desk).to_contain_text("确认只在本机有效")
    assert not any(s in area.inner_text()+json.dumps(requests) for s in
                   (_APP,_CHAT,"Example/qa","synthetic-private-body",str(ui.home),"webhookSecret"))
    desk.locator(".ei-preview").scroll_into_view_if_needed()
    ui.shot("direct-read")
    desk.get_by_label("放到哪个话题").select_option(index=1)
    ui.tap("填入待办草稿",desk)
    if ui.fresh:
        field=ui.dialog.get_by_role("textbox",name="待办内容")
        expect(field).to_have_value(re.compile(re.escape(_TITLE)),timeout=20000)
        ui.tap("保存待办",ui.dialog)
        expect(field).to_have_count(0,timeout=20000)
    else:
        expect(desk).to_contain_text("已有此待办",timeout=20000)
        ui.shot("no-duplicate")
        # Revoke the disposable test policy after preview. The next read must
        # clear the visible material and cannot write a second task.
        policy=ui.home/"local.json"
        value=json.loads(policy.read_text())
        value["expiresAt"]=int(time.time())-1
        policy.write_text(json.dumps(value))
        ui.tap("填入待办草稿",desk)
        expect(desk).to_contain_text("授权、收件库或内容有变化",timeout=15000)
        expect(desk).not_to_contain_text(_TITLE)
        expect(ui.btn("填入待办草稿",desk)).to_have_count(0)
        expect(desk).to_contain_text("用有效策略重新打开个人空间")
        ui.shot("policy-expired")
        ui.row["revokedPolicyClearedBeforeDraft"]=True
    assert len(writes)==int(ui.fresh)
    checks=[r for r in requests if r["op"]=="issues"]
    assert len(checks)>=2 and "revision" not in checks[0] and "revision" in checks[1]
    database=ui.home/"receipts"/"github-received-v1.sqlite3"
    assert sha256(database.read_bytes()).hexdigest()==ui.row["databaseBefore"]
    ui.row.update(installedWorker=True,deliveries=2,acknowledged=2,boardWrites=len(writes),
                  issueChecks=len(checks),databaseUnchanged=True,manualFilesSelected=0)
