"""Exercise the original Worker and parsers offline, then import only exported projections."""
import base64
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
TITLE = "核对手册的章节标题"
MESSAGE = "周末书房需要几把椅子？"

# No account or service. Only the Queue transport is in memory. The Worker
# validates the request and creates the precise envelope used by the consumer.
_WORKER = r"""
import {createHmac} from 'node:crypto';
import assert from 'node:assert/strict';
globalThis.fetch=()=>{throw Error("network disabled")};
let data="";
for await (const s of process.stdin) data+=s;
const {source,secret,raw}=JSON.parse(data);
const worker=(await import("data:text/javascript;base64,"+source)).default;
const signature="sha256="+createHmac("sha256",secret).update(raw).digest("hex");
const messages=[];
const response=await worker.fetch(new Request("https://example.invalid/github/issues",{
  method:"POST",headers:{"content-type":"application/json","x-github-event":"issues",
    "x-hub-signature-256":signature},body:raw
}),{GITHUB_REPOSITORY:"Example/qa",GITHUB_WEBHOOK_SECRET:secret,
  ISSUES:{async send(body,options){messages.push([body,options])}}});
assert.equal(response.status,202);
assert.deepEqual(messages,[[{version:1,event:"issues",signature,raw},{contentType:"json"}]]);
process.stdout.write(JSON.stringify(messages[0][0]));
"""


def worker_source(env):
    path = "integrations/github-issues/worker.mjs"
    if (ROOT / path).is_file():
        return (ROOT / path).read_bytes()
    # Sparse working trees may omit integrations/. Use the local tree only.
    return subprocess.check_output(["git", "cat-file", "blob", "HEAD:"+path], cwd=ROOT,
                                   env=dict(env, GIT_NO_LAZY_FETCH="1"), stderr=subprocess.DEVNULL, timeout=10)


def write(path, value):
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode())


def issue_flow(folder, app, env):
    from test_pull_issue_intake import Intake
    from export_issue_intake import export, queue
    source = worker_source(env)
    event = dict(action="opened", repository={"full_name":"Example/qa"},
                 issue=dict(id=73, number=17, title=TITLE, body="offline-private-body",
                            html_url="https://github.com/Example/qa/issues/17",
                            created_at=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()))
    raw = json.dumps(event, ensure_ascii=False, indent=2)
    # Reuse the project's disposable random test material and HTTPS prohibition.
    fixture = Intake()
    try:
        fixture.setUp()
        if os.environ.get("ZHAN_TEST_MINIFLARE") == "1":
            from test_local_issue_intake import runtime_flow
            runtime_flow(fixture, raw)
        else:
            fixture.save(fixture.policy, dict(fixture.p, includeTitles=True))
            fixture.p["includeTitles"] = True
            payload = dict(source=base64.b64encode(source).decode(), secret=fixture.c["webhookSecret"], raw=raw)
            envelope = subprocess.check_output([shutil.which("node"), "--input-type=module", "-e", _WORKER],
                                               cwd=folder, env=env, input=json.dumps(payload).encode(),
                                               stderr=subprocess.DEVNULL, timeout=15)
            fixture.messages = [dict(lease_id="local1", metadata={"CF-Content-Type":"json"},
                                     body=base64.b64encode(envelope).decode())]
            assert fixture.pull() == (1, 1, 1)
            fixture.messages[0]["lease_id"] = "local2"
            assert fixture.pull() == (1, 0, 1)
            assert [step for step,_ in fixture.calls] == ["pull","ack","pull","ack"]
            fixture.save(fixture.policy, dict(fixture.p, allowPull=False))
        fixture.keys.unlink()
        database = fixture.store / "github-received-v1.sqlite3"
        before = sha256(database.read_bytes()).digest()
        received = folder / "received.json"
        command = [sys.executable, "-IB", app.parent / "tools/zhan_intake_export.py",
                   "--policy", fixture.policy, "--output", received,"--confirmations"]
        def run(args):
            return subprocess.run(args, env=env, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=15).returncode
        assert run(command+["--page","2"]) == 0 and not received.exists()
        assert run(command) == 0 and run(command) != 0
        assert sha256(database.read_bytes()).digest() == before
        item, = json.loads(received.read_bytes())["items"]
        assert item["reference"] == "#17" and item["title"] == TITLE and item["status"] == "received"
        assert item["queue"]["deliveries"]==item["queue"]["confirmed"]==2 and item["queue"]["lastConfirmedAt"]>0
        assert received.stat().st_mode & 0o777 == 0o600
        assert not any(v.encode() in received.read_bytes() for v in ["offline-private-body","Example/qa",*fixture.c.values()])
        assert not fixture.block.called
    finally:
        fixture.doCleanups()

    # The legacy exporter insists on detached owner-only records and its own
    # console-core validator. Never run a planner or examine an actual queue.
    for action, name in (("opened","opened"), ("closed","closed")):
        copy = folder / ("copy-"+name)
        copy.mkdir(mode=0o700)
        data = json.dumps(dict(event, action=action), ensure_ascii=False, indent=2).encode()
        key = queue._identity(dict(repository="Example/qa"), data)
        summary = queue._event_summary("github", data, "issues", int(time.time())-(20 if action=="opened" else 10))
        row = dict(version=1,status="processed",digest=sha256(data).hexdigest(),inbox=summary)
        if action=="opened":
            assert key==item["id"]
            row["proposalRequest"]=sha256(b"offline-projection").hexdigest()
        write(copy / (key+".json"), row)
        assert export(copy,folder / (name+".json"),True)==1
    return sha256(source).hexdigest()


def feishu_flow(folder, env):
    # Import only the two old pure parsers. -S excludes third-party SDKs.
    body = dict(header={"event_type":"im.message.receive_v1"},
                event=dict(message=dict(message_id="om_private_01",chat_id="oc_private",chat_type="group",
                                        message_type="text",content=json.dumps({"text":"@_user_1 "+MESSAGE})),
                           sender={"sender_type":"user","sender_id":{"open_id":"ou_private"}}))
    source = """
import json, sys
sys.path.insert(0,sys.argv[1])
import feishu_bot, feishu_bridge
event=json.load(sys.stdin)
print(json.dumps(feishu_bot.parse_event(event)))
print(json.dumps(feishu_bridge.parse_incoming_event(event)))
event['event']['message']['message_id']='om_private_02'
event['event']['message']['content']=json.dumps({'text':'活动几点开始？'})
print(json.dumps(feishu_bridge.parse_incoming_event(event)))
"""
    lines = subprocess.check_output([sys.executable, "-IBS", "-c", source, ROOT/"backend/scripts"],
                                    input=json.dumps(body).encode(), env=env, cwd=folder,
                                    stderr=subprocess.DEVNULL, timeout=15).splitlines()
    assert len(lines)==3
    write(folder/"question.json", lines[0])
    write(folder/"messages.jsonl", b"\n".join(lines[1:])+b"\n")


def feishu_check(ui, folder, area):
    """Run the installed helper under a standalone synthetic environment, never the user's shell."""
    check_root=folder/("preflight-"+ui.row["phase"])
    check_root.mkdir(mode=0o700)
    env=dict(PATH=os.defpath, LANG="C.UTF-8", HOME=str(check_root), TMPDIR=str(check_root))
    synthetic=dict(FEISHU_APP_ID="cli_only_local_checks", FEISHU_APP_SECRET="offline-placeholder-for-selfcheck",
                   FEISHU_CHAT_ID="oc_private_test_group_01")
    known=sha256(synthetic["FEISHU_CHAT_ID"].encode()).hexdigest()[:12]
    def create(name, values):
        target=check_root/(name+".json")
        result=subprocess.run([sys.executable, "-IB", ui.app.parent/"tools/zhan_feishu_reminder.py",
            "--check-config", "--report", target], env=dict(env, **values), cwd=check_root,
            capture_output=True, timeout=10)
        assert result.returncode==0 and not result.stderr and target.stat().st_mode & 0o777 == 0o600
        assert result.stdout==target.read_bytes()
        assert all(value.encode() not in result.stdout for value in synthetic.values())
        data=json.loads(result.stdout)
        assert data["connected"] is False and data["sent"] is False
        return data
    assert create("missing", {})["secretState"]=="missing"
    assert create("invalid", dict(synthetic,FEISHU_CHAT_ID="ou_private_person"))["chatState"]=="invalid"
    good=create("complete", synthetic)
    assert good["chatTag"]==known
    write(check_root/"older.json",dict(good,checkedAt=good["checkedAt"]-400))
    write(check_root/"tampered.json",dict(good,sent=True,other="never-share-private"))
    # Real, owner-only local registration, restart and revocation. Never run
    # --bind or --send-once here. No simulated verified state enters the UI.
    state=check_root/"bindings"
    state.mkdir(mode=0o700)
    def manage(*args, register=False):
        result=subprocess.run([sys.executable, "-IB", ui.app.parent/"tools/zhan_feishu_reminder.py",
            "--state", state, *args], env=dict(env, **synthetic) if register else env,
            cwd=check_root, capture_output=True, timeout=10)
        assert result.returncode==0 and not result.stderr
        assert all(value.encode() not in result.stdout for value in synthetic.values())
        return json.loads(result.stdout)
    def snapshot(status):
        target=check_root/(status+".json")
        row=manage("--binding-status","--report",target)
        assert row==json.loads(target.read_bytes()) and row["status"]==status
        assert row["verifiedAt"] is None and target.stat().st_mode & 0o777==0o600
        return row
    snapshot("unbound")
    assert manage("--prepare-binding","--valid-minutes","60","--expect-chat-tag",known,
                  register=True)["status"]=="pending"
    pending=snapshot("pending")
    assert pending["chatTag"]==known and pending["expiresAt"]-pending["preparedAt"]==3600
    assert manage("--revoke")["status"]=="revoked"
    revoked=snapshot("revoked")
    assert revoked["revokedAt"]>=pending["preparedAt"]
    write(check_root/"bad-binding.json",dict(revoked,secret="never-share-private"))
    p=ui.p
    exposed=[]
    def inspect(request):
        if request.method=="POST" and any(marker in (request.post_data or "") for marker in
            [*synthetic.values(),known,"never-share-private","zhan.feishu-config-check/v1","zhan.feishu-binding/v1"]):
            exposed.append(True)
    p.on("request",inspect)
    try:
        summary=area.get_by_text("飞书配置自查", exact=True)
        summary.click()
        guide=area.get_by_text("如何生成自查文件", exact=True)
        guide.click()
        expect(area).to_contain_text("--check-config --report")
        guide.click()
        result=area.get_by_role("region",name="飞书自查结果")
        expect(result).to_have_count(0)
        def choose(name):
            with p.expect_file_chooser() as picked:
                ui.tap("选入自查文件",area)
            picked.value.set_files(check_root/(name+".json"))
        choose("missing")
        expect(result).to_contain_text("应用编号 未注入")
        expect(result).to_contain_text("应用密钥 未注入")
        expect(result).to_contain_text("群编号 未注入")
        if ui.fresh:
            result.evaluate("el=>el.scrollIntoView({block:'center'})")
            ui.shot("feishu-missing")
        choose("invalid")
        expect(result).to_contain_text("群编号 格式待核对")
        expect(result.get_by_role("textbox")).to_have_count(0)
        choose("older")
        expect(result).to_contain_text("已超过 5 分钟")
        choose("complete")
        expect(result).to_contain_text("尚未联网核验凭据或群权限")
        expect(result).to_contain_text("自查不绑定企业")
        field=result.get_by_role("textbox")
        field.fill("000000000000")
        expect(result).to_contain_text("群标签不一致")
        field.fill("oc_invalid")
        expect(field).to_have_value("")
        field.fill(known)
        expect(result).to_contain_text("群标签与这份自查一致")
        result.evaluate("el=>el.scrollIntoView({block:'center'})")
        ui.shot("feishu-offline")
        choose("tampered")
        expect(result).to_have_count(0)
        expect(area.get_by_role("alert")).to_contain_text("无法读取自查文件")
        assert all(marker not in area.inner_text() for marker in [*synthetic.values(),"never-share-private"])
        choose("complete")
        expect(field).to_have_value("")
        summary.click()
        expect(result).to_have_count(0)
        summary.click()
        expect(result).to_have_count(0)
        summary.click()
        link=area.get_by_text("飞书绑定与撤销",exact=True)
        link.click()
        guide=area.get_by_text("如何绑定、撤销和核对",exact=True)
        guide.click()
        expect(area).to_contain_text("--binding-status --report")
        guide.click()
        record=area.get_by_role("region",name="飞书绑定记录")
        def choose_binding(name):
            with p.expect_file_chooser() as picked:
                ui.tap("选入绑定记录",area)
            picked.value.set_files(check_root/(name+".json"))
        choose_binding("unbound")
        expect(record).to_contain_text("没有本机登记")
        choose_binding("pending")
        expect(record).to_contain_text("不能发送提醒")
        record.get_by_role("textbox").fill(known)
        expect(record).to_contain_text("群标签与这份记录一致")
        record.evaluate("el=>el.scrollIntoView({block:'center'})")
        ui.shot("feishu-registration")
        choose_binding("bad-binding")
        expect(record).to_have_count(0)
        expect(area.get_by_role("alert")).to_contain_text("无法读取绑定记录")
        choose_binding("revoked")
        expect(record).to_contain_text("本机已撤销绑定")
        expect(record.get_by_role("textbox")).to_have_value("")
        assert all(marker not in area.inner_text() for marker in [*synthetic.values(),"never-share-private"])
        record.evaluate("el=>el.scrollIntoView({block:'center'})")
        ui.shot("feishu-revoked")
        ui.tap("清除绑定预览",area)
        expect(record).to_have_count(0)
        link.click()
        ui.row["feishuBinding"]=dict(localRegistration=True,localRevocation=True,verified=False,sent=False)
        assert not exposed
        ui.row["feishuPreflight"]=dict(masked=True,missing=True,invalid=True,outdated=True,
                                       compared=True,connected=False,sent=False)
    finally:
        p.remove_listener("request",inspect)


def intakeflow(ui):
    folder=ui.home/"offline-receipts"
    p=ui.p
    if ui.fresh:
        folder.mkdir(mode=0o700)
        env=dict(PATH=os.defpath, LANG="C.UTF-8", HOME=str(ui.home), TMPDIR=str(ui.home))
        ui.row.update(workerSource=issue_flow(folder,ui.app,env),singleReceipt=True,redeliveries=1)
        feishu_flow(folder,env)
        ui.start_chat()
        ui.inp.fill("本机收件核对")
        ui.tap("存为本机笔记")
        expect(ui.log).to_contain_text("本机收件核对",timeout=20000)
        ui.leave()
    writes=[]
    def track(request):
        if request.method=="POST" and request.url.endswith("/dialogue/board") and request.post_data_json.get("change"):
            writes.append(True)
    p.on("request",track)

    def open_panel():
        ui.tap("菜单与对话")
        p.get_by_label("搜索工作台").fill("外部工单")
        p.locator(".drawer-results").get_by_text("外部工单",exact=True).first.click()
        if not area.evaluate("el=>el.open"):
            area.locator("summary").first.click()

    area=p.locator(".external-intake")
    imports=area.get_by_label("选择外部工单或飞书副本")
    preview=area.locator(".ei-preview")
    draft=ui.btn("填入待办草稿",area)

    def select(*files):
        imports.set_input_files([folder/name for name in files])

    def capture(name):
        preview.evaluate("el=>el.scrollIntoView({block:'center'})")
        ui.shot(name)

    def save(text):
        area.get_by_label("放到哪个话题").select_option(index=1)
        ui.tap("填入待办草稿",area)
        if ui.fresh:
            field=ui.dialog.get_by_role("textbox",name="待办内容")
            expect(field).to_have_value(re.compile(re.escape(text)),timeout=20000)
            ui.tap("保存待办",ui.dialog)
            expect(field).to_have_count(0,timeout=20000)
        else:
            expect(preview).to_contain_text("已有此待办",timeout=20000)

    open_panel()
    feishu_check(ui,folder,area)
    if ui.fresh:
        select("received.json","closed.json","opened.json")
        expect(preview).to_contain_text("工单已关闭")
        expect(draft).to_have_count(0)
        preview.locator("summary").click()
        expect(preview).to_contain_text("初次登记")
        expect(preview).to_contain_text("已关闭")
        expect(area).to_contain_text("3 份副本，1 条可查看")
        capture("closed")
        ui.row["closedBlocked"]=True
        select("closed.json")
        expect(area).to_contain_text("1 份副本，1 条可查看")
        expect(draft).to_have_count(0)
        select("question.json","received.json")
        expect(area.get_by_role("alert")).to_contain_text("分开选择")
        expect(preview).to_have_count(0)
        select("received.json","opened.json")
        expect(preview).to_contain_text("工单编号和标识一致")
    else:
        select("received.json")
        expect(preview).to_contain_text("仅记录收到的新工单")
    expect(preview).to_contain_text("自本机开始记录后，收到投递 2 次，队列确认 2 次")
    if os.environ.get("ZHAN_TEST_MINIFLARE") == "1":
        expect(preview).to_contain_text("确认只在本机有效")
        ui.row["nativeQueue"] = "Miniflare 5.20261217.1"
    expect(preview).to_contain_text(TITLE)
    assert not any(x in area.inner_text() for x in ["offline-private-body","Example/qa","sha256="])
    capture("issue")
    save(TITLE)
    if ui.fresh:
        p.reload(wait_until="commit")
        ui.btn("菜单与对话").wait_for()
        open_panel()
        select("messages.jsonl","question.json")
        expect(area).to_contain_text("2 份副本，2 条可查看，已合并 1 条")
    else:
        select("question.json")
        expect(area).to_contain_text("1 份副本，1 条可查看")
    expect(preview).to_contain_text(MESSAGE)
    assert not any(x in area.inner_text() for x in ["om_private","oc_private","ou_private","@_user_"])
    capture("message")
    save(MESSAGE)
    if not ui.fresh:
        capture("deduplicated")
        ui.row["duplicatePrevented"]=True
        ui.tap("清除预览",area)
        expect(preview).to_have_count(0)
    assert len(writes)==(2 if ui.fresh else 0)
    assert ui.api("dialogue")["rooms"][0]["todoCount"]==2
    ui.row.update(localQueue=True, externalAccounts=False, boardWrites=len(writes), todos=2)
