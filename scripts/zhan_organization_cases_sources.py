"""Installed, offline desktop. Choose v1 files via the native file picker only."""
from datetime import datetime,timezone
from hashlib import sha256
import json
import re
from playwright.sync_api import expect


def snapshots(ui):
    p=ui.p
    def observe(response):
        if response.status>=400:
            tail=response.url.rsplit("/",1)[-1]
            ui.row.setdefault("failedReads",[]).append([response.status,
                tail if tail in {"snapshots","attention","dialogue","funding","device","sources"} else "other"])
    p.on("response",observe)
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
    cost=dict(generatedAt=now,ledgerRows=1,byPersonCostUsd={"阿林":2},
              tokenAccount=dict(schema="token-account/v1",countedRows=2,totals=dict(total=12),
                byWhoModel=[dict(who="阿林",model="本机甲",rows=1,total=8),
                            dict(who="阿林",model="本机乙",rows=1,total=4)]),
              costEstimate=dict(schema="cost-estimate/v1",cost_source="price_map_estimate",
                countedDayModelRows=3,estimatedCostUsdTotal=.3333,totalTokens=25,
                byMember=[dict(member="阿林",days=1,totalTokens=15,estimatedCostUsd=.1111),
                          dict(member="阿青",days=2,totalTokens=10,estimatedCostUsd=.2222)]))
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
           "quota-live.json":json.dumps(quota).encode()+b" "*800000,
           "cost-live.json":json.dumps(cost,ensure_ascii=False).encode()}
    choose(files)
    ui.shot("mounted")
    details=ui.api("dialogue/snapshots")
    ui.row["mountedBytes"]=sum(item["size"] for item in details["files"])
    assert details["mode"]=="selected" and len(details["files"])==3
    assert ui.row["mountedBytes"]>800000
    expected={name:(len(raw),sha256(raw).hexdigest()) for name,raw in files.items()}
    assert {r["name"]:(r["size"],r["sha256"]) for r in details["files"]}==expected
    pending=ui.api("dialogue/attention")
    assert pending["linked"] and pending["channels"]==(1 if ui.fresh else 0)
    invalid=json.dumps({"password":quota["pending"]["qoder-cn"]}).encode()
    choose({"quota-live.json":invalid},False)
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
    bill.get_by_text("订阅额度",exact=True).scroll_into_view_if_needed()
    ui.shot("funding")
    detail=bill.locator("details").filter(has=p.locator("summary").filter(has_text="按旧代号"))
    detail.locator("summary").click()
    expect(detail.locator("dt")).to_have_text(["观测用量 · 阿林","观测用量 · 阿林","牌价估算 · 阿林","牌价估算 · 阿青"])
    expect(detail.locator("dd:not(.funding-note)")).to_have_text(["8 词元","4 词元","USD 0.1111","USD 0.2222"])
    expect(detail).to_contain_text("不计入成员实付")
    expect(bill).to_contain_text("USD 2")
    detail.scroll_into_view_if_needed()
    ui.row["separateCharges"]=dict(observations=2,estimates=2,ledger=1)
    ui.shot("estimates")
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
    expect(p.get_by_text("在个人空间记下第一个想法")).to_have_count(0)
    ui.shot("channel")
    if ui.fresh:
        desk.locator("summary").filter(has_text="待我定").first.click()
        desk.get_by_label("章节名是否沿用？").dblclick()
        p.get_by_label("我的选择").select_option("answer")
        p.get_by_label("我的答复").fill("沿用章节名，更新版本号。")
        p.get_by_text("查看关联任务与分支",exact=True).click()
        expect(p.get_by_role("dialog")).to_contain_text("上级　修订手册")
        expect(p.get_by_role("dialog")).to_contain_text("当前任务　核对标题")
        expect(p.get_by_label("我的答复")).to_have_value("沿用章节名，更新版本号。")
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


def shortcuts(ui):
    """Run from the search box only. No helper expands the target on arrival."""
    p=ui.p
    def find(label):
        # A modal returns to its originating menu. A paper closes the drawer.
        if not p.get_by_label("搜索工作台").is_visible():
            ui.tap("菜单与对话")
        p.get_by_label("搜索工作台").fill(label)
        result=p.locator(".drawer-results").get_by_text(label,exact=True)
        expect(result).to_have_count(1,timeout=20000)
        result.click()
        ui.row.setdefault("commands",[]).append(label)
        print(ui.row["phase"],"opened",label,flush=True)

    def close(tool):
        ui.tap("返回",p.locator(tool))
        ui.tap("返回",p.locator(".room-paper").filter(has=p.locator(".room-trace")))

    def select(area,name,document):
        ui.tap("接入旧版快照",area)
        raw=json.dumps(document,ensure_ascii=False).encode()
        with p.expect_file_chooser() as dialog:
            ui.tap("选择快照文件",area)
        with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/dialogue/snapshots"),timeout=60000) as event:
            dialog.value.set_files([dict(name=name,mimeType="application/json",buffer=raw)])
        assert event.value.status==200
        current=ui.api("dialogue/snapshots")
        only,=current["files"]
        assert current["mode"]=="selected" and only["name"]==name and only["sha256"]==sha256(raw).hexdigest()
        ui.row.setdefault("inline",[]).append(name)

    assert ui.api("dialogue/snapshots")["mode"]=="none"
    for name,selector in (("发件箱",".org-delivery"),("上下文水位",".room-context:not(.org-delivery)")):
        find(name)
        fold=ui.dialog.locator("details"+selector).first
        expect(fold).to_have_js_property("open",True)
        expect(fold.locator("summary").first).to_be_in_viewport()
        ui.tap("返回",ui.dialog)
    for name,selector,value in (("事件流与记忆审计",".member-audit","当前范围没有可显示的记录"),
                                ("离线事件回放",".orca-replay","尚未选择事件副本")):
        find(name)
        region=p.locator(".room-activity "+selector).first
        expect(region).to_have_js_property("open",True)
        expect(region).to_contain_text(value,timeout=35000)
        expect(region.locator("summary").first).to_be_in_viewport()
        close(".room-activity")
    for name,tool in (("实时搜查",".room-activity"),("数据新鲜度",".room-device")):
        find(name)
        area=p.get_by_role("region",name=name,exact=True)
        expect(ui.btn(name,area)).to_have_attribute("aria-expanded","true")
        expect(area).to_contain_text("尚未接入旧版记录",timeout=35000)
        expect(ui.btn(name,area)).to_be_in_viewport()
        close(tool)
    find("额度与费用")
    billing=p.get_by_role("region",name="旧版额度与费用")
    expect(billing).to_contain_text("尚未读入",timeout=35000)
    ui.shot("funding-empty")
    select(billing,"quota-live.json",dict(providers=[
        dict(provider="glm",ok=True,lanes=[dict(percentage=35)]),
        dict(provider="minimax",ok=True,status="read_failed",lanes=[dict(remain_week_pct=91)])]))
    expect(billing).to_contain_text("剩余 65%",timeout=35000)
    expect(billing).to_contain_text("旧版未读到额度")
    expect(billing).not_to_contain_text("91%")
    ui.shot("funding-here")
    close(".room-activity")
    find("接入旧版快照")
    files=p.get_by_role("region",name="接入旧版快照")
    expect(ui.btn("断开本批",files)).to_be_visible(timeout=35000)
    ui.tap("断开本批",files)
    expect(files).to_contain_text("已断开",timeout=35000)
    close(".room-device")
    find("频道任务")
    desk=p.get_by_role("region",name="频道记录")
    select(desk,"console-attention.json",dict(schema="console-attention/v1",channels=[],attention=[],
        tasks=[dict(id="one",parent=None,instruction="更新欢迎语",state="waiting"),
               dict(id="two",parent="one",instruction="核对欢迎语",state="waiting")]))
    expect(desk.get_by_label("子任务　核对欢迎语")).to_be_visible(timeout=35000)
    ui.shot("channel-here")
    assert ui.row["posts"].count("channel-desk/decide")==0
    assert len(ui.row["commands"])==9 and len(ui.row["inline"])==2
    assert ui.api("dialogue/attention")["linked"]


def patrolmail(ui):
    """Keep the foreground browser untouched through a real scheduled receipt scan."""
    inspectmail(ui,automatic=True)


def inspectmail(ui,*,automatic=False):
    """Lose a real POST response, then on restart cut the request before receipt."""
    ui.start_chat()
    endpoint=ui.origin+"/api/stage-e/dialogue"
    sent,lookup=[],[]
    def intercept(route):
        req=route.request
        if req.method!="POST":
            route.fallback()
            return
        sent.append(req.post_data_json["requestId"])
        if ui.fresh:
            # Real localhost only. No synthetic ACK or submission on retry.
            answer=route.fetch(max_redirects=0,max_retries=0)
            assert answer.status==200
            assert answer.json().get("liveDispatch") is not True
            answer.dispose()
        route.abort()
    def track(req):
        if req.url.startswith(endpoint+"/request/"):
            assert req.method=="GET"
            lookup.append(req.url.rsplit("/",1)[-1])
    ui.p.on("request",track)
    ui.p.route(endpoint,intercept)
    if not ui.fresh:
        expect(ui.log).to_contain_text("第一笔需要核对",timeout=30000)
    ui.inp.fill("第一笔需要核对" if ui.fresh else "第二笔未到达服务端")
    ui.tap("存为本机笔记")
    expect(ui.btn("核对原消息")).to_be_visible(timeout=35000)
    ui.tap("历史")
    box=ui.dialog.locator(".org-delivery")
    box.locator("summary").click()
    expect(ui.btn("只查回执",box)).to_be_enabled(timeout=25000)
    expect(box).to_contain_text("最近本地巡检",timeout=15000)
    expect(box).to_contain_text("1 条送达待核对")
    expect(box).not_to_contain_text("最近查回执")
    assert len(sent)==1 and lookup==sent
    ui.shot("uncertain")
    if automatic:
        from time import monotonic
        started=monotonic()
        expect(box).to_contain_text("最近查回执",timeout=92000)
        elapsed=monotonic()-started
        if ui.fresh:
            expect(box).to_contain_text("已送达本机",timeout=15000)
            expect(ui.btn("只查回执",box)).to_have_count(0)
        else:
            expect(box).to_contain_text("1 条送达待核对")
            expect(ui.btn("只查回执",box)).to_be_enabled(timeout=12000)
        ui.shot("auto-found" if ui.fresh else "auto-missing")
        assert len(sent)==1 and lookup==sent*2
        rooms=ui.api("dialogue")["rooms"]
        assert len(rooms)==1 and rooms[0]["revision"]==1
        ui.row.update(submissions=len(sent),registeredInThisRun=int(ui.fresh),manualChecks=0,
                      preflightChecks=1,scheduledChecks=1,repeated=0,retainedTurns=1,
                      waitedSeconds=round(elapsed,2))
        return
    ui.tap("只查回执",box)
    if ui.fresh:
        expect(box).to_contain_text("已送达本机",timeout=20000)
        expect(ui.btn("只查回执",box)).to_have_count(0)
    else:
        expect(box).to_contain_text("暂未查到回执",timeout=20000)
        expect(ui.btn("只查回执",box)).to_be_enabled(timeout=10000)
    expect(box).to_contain_text("最近查回执")
    ui.shot("found" if ui.fresh else "not-found")
    assert len(sent)==1 and lookup==sent*2
    rooms=ui.api("dialogue")["rooms"]
    assert len(rooms)==1 and rooms[0]["revision"]==1
    ui.row.update(submissions=len(sent),registeredInThisRun=int(ui.fresh),manualChecks=1,
                  preflightChecks=1,repeated=0,retainedTurns=1)


def routinesindex(ui):
    p=ui.p
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("任务")
    p.locator(".drawer-results").get_by_text("任务",exact=True).first.click()
    fold=p.locator("details").filter(has=p.locator("summary").get_by_text("定时例程总览",exact=True)).first
    fold.locator("summary").click()
    if ui.fresh:
        expect(fold).to_contain_text("还没有已配置的例程",timeout=25000)
    fold.get_by_label("按成员查看例程").select_option(label="户部")
    routine=fold.get_by_role("region",name="成员例程")
    ui.tap("定时例程",routine)
    if ui.fresh:
        ui.tap("新建例程",routine)
        ui.tap("保存例程",routine)
        ui.tap("启用",routine)
        expect(routine).to_contain_text("下次",timeout=20000)
        ui.tap("暂停",routine)
        expect(ui.btn("启用",routine)).to_be_enabled()
    expect(fold).to_contain_text("户部",timeout=25000)
    expect(fold).to_contain_text("已暂停",timeout=25000)
    ui.shot("routine-index")
    ui.row["routinePaused"]=True
