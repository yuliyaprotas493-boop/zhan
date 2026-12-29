"""Installed, offline desktop. Choose v1 files via the native file picker only."""
from datetime import datetime,timezone
from hashlib import sha256
import json
import re
from playwright.sync_api import expect


def snapshots(ui):
    p=ui.p
    # Deliberately generated records, no real account data or charges.
    when="2026-12-28T11:00:00Z"
    source=dict(schema="console-attention/v1",
        tasks=[dict(id="intro",parent=None,instruction="修订手册",state="waiting"),
               dict(id="name",parent="intro",channel_id="edit",owner="小林",instruction="核对标题",state="waiting")],
        channels=[dict(id="edit",name="编辑部",members=["小林","小青"])],
        attention=[dict(id="q1",task_id="name",type="question",title="章节名是否沿用？",state="open",
                        created_at=when,revision=1)])
    now=datetime.now(timezone.utc).isoformat()
    quota=dict(providers=[
        dict(provider="minimax",ok=True,lanes=[dict(model="general",remain_5h_pct=0,remain_week_pct=19.5)]),
        dict(provider="glm",ok=True,lanes=[dict(unit=6,percentage=61,remain_pct=39)]),
        dict(provider="qoder-cn",ok=False,status="pending_registration",needs="NEVER-DISPLAY-THIS")],
        fetched_at=now,pending={"qoder-cn":"NEVER-DISPLAY-THIS"})
    area=p.get_by_role("region",name="接入旧版快照")

    def nav(label):
        ui.tap("菜单与对话")
        p.get_by_label("搜索工作台").fill(label)
        p.locator(".drawer-results").get_by_text(label,exact=True).click()

    def panel():
        ui.menu("设备与存储")
        ui.tap("接入旧版快照",area)

    def choose(files,ok=True):
        label="换一批快照" if ui.btn("换一批快照",area).count() else "选择快照文件"
        with p.expect_file_chooser() as picked:
            ui.tap(label,area)
        with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/dialogue/snapshots"),timeout=90000) as reply:
            picked.value.set_files([dict(name=k,mimeType="application/json",buffer=v) for k,v in files.items()])
        assert reply.value.status==(200 if ok else 409),reply.value.status
        if ok:
            expect(area).to_contain_text("已核对 "+str(len(files))+" 份原件",timeout=60000)
        else:
            expect(ui.btn("重新读取来源",area)).to_be_visible(timeout=60000)

    assert ui.api("dialogue/snapshots")["mode"]=="none"
    panel()
    expect(ui.btn("选择快照文件",area)).to_be_visible(timeout=30000)
    files={"console-attention.json":json.dumps(source,ensure_ascii=False).encode(),
           "quota-live.json":json.dumps(quota).encode()+b" "*800000}
    choose(files)
    ui.shot("mounted")
    details=ui.api("dialogue/snapshots")
    ui.row["mountedBytes"]=sum(item["size"] for item in details["files"])
    assert details["mode"]=="selected" and len(details["files"])==2
    assert ui.row["mountedBytes"]>800000
    expected={name:(len(raw),sha256(raw).hexdigest()) for name,raw in files.items()}
    assert {r["name"]:(r["size"],r["sha256"]) for r in details["files"]}==expected
    pending=ui.api("dialogue/attention")
    assert pending["linked"] and pending["channels"]==(1 if ui.fresh else 0)
    choose({"quota-live.json":b'{"password":"not-a-secret"}'},False)
    assert ui.api("dialogue/snapshots")["stamp"]==details["stamp"]
    ui.tap("重新读取来源",area)
    expect(ui.btn("断开本批",area)).to_be_visible(timeout=35000)
    ui.tap("数据新鲜度")
    health=p.get_by_role("region",name="数据新鲜度")
    expect(health).to_contain_text("这批快照由你选入",timeout=45000)
    ui.shot("health")
    ui.tap("返回",p.locator(".room-device"))
    p.locator(".room-trace .org-forward").filter(has_text="活动与用量").click()
    ui.tap("额度与费用")
    bill=p.get_by_role("region",name="旧版额度与费用")
    for part in ["剩余 19.5%","剩余 39%，已用 61%","待登记只读凭证"]:
        expect(bill).to_contain_text(part,timeout=45000)
    assert "NEVER-DISPLAY-THIS" not in bill.inner_text()
    ui.shot("funding")
    ui.row.update(deniedSensitive=True,providerReadings=2,pendingRegistration=1)
    ui.tap("返回",p.locator(".room-activity"))
    ui.tap("返回",p.locator(".room-paper").filter(has=p.locator(".room-trace")))
    nav("频道任务")
    desk=p.get_by_role("region",name="频道记录")
    fold=desk.locator("summary").filter(has_text="频道任务树").first
    expect(fold).to_be_visible(timeout=45000)
    if not fold.evaluate("s=>s.parentElement.open"):
        fold.click()
    expect(desk.get_by_label("子任务　核对标题")).to_be_visible()
    ui.shot("channel")
    if ui.fresh:
        desk.locator("summary").filter(has_text="待我定").first.click()
        desk.get_by_label("章节名是否沿用？").dblclick()
        p.get_by_label("我的选择").select_option("answer")
        p.get_by_label("我的答复").fill("沿用章节名，更新版本号。")
        ui.tap("保存到本机")
        expect(p.get_by_role("dialog")).to_have_count(0,timeout=60000)
    saved=ui.api("channel-desk")
    assert not saved["attention"] and saved["historyCount"]==1
    assert saved["history"][0]["note"]=="沿用章节名，更新版本号。"
    confirmed=ui.api("dialogue/snapshots")
    assert confirmed["stamp"]==details["stamp"] and confirmed["files"]==details["files"]
    ui.row.update(saved=1,verifiedOriginals=len(expected),sameSelection=True,decisionPosts=ui.row["posts"].count("channel-desk/decide"))
    assert ui.row["decisionPosts"]==int(ui.fresh)
    if not ui.fresh:
        panel()
        ui.tap("断开本批",area)
        expect(area).to_contain_text("已断开",timeout=30000)
        ui.shot("disconnected")
        assert ui.api("dialogue/snapshots")["mode"]=="none"
        assert not ui.api("dialogue/attention")["linked"]
        assert not ui.api("channel-desk")["connected"]
        ui.row["released"]=True
