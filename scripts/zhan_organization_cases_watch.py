"""Installed V9, real shared SSE and 30-second worker. All input files belong to this test."""
from datetime import datetime, timezone
import json
from pathlib import Path
import runpy
import time

from playwright.sync_api import expect


_PRIVATE = "private-watch-fixture-never-display"
_LINES = ("collector","quota","orca","infra","cost","context","queue","backup","sse","freshness")


def _reports(home, root, *, stale):
    # Run the original checker against isolated files only. No default_paths,
    # process discovery, collector, hook, network request or live writer.
    probe = runpy.run_path(str(Path(__file__).resolve().parents[1]/"backend/orca/freshness_probe.py"))["probe"]
    samples = home/"probe-inputs"
    samples.mkdir(mode=0o700,exist_ok=True)
    now = time.time()
    def iso(age):
        return datetime.fromtimestamp(now-age,timezone.utc).isoformat()
    stamp = iso(0)
    running = 3 if stale else 1
    counts = dict(running=running,unverified=0,active=int(stale))
    workers = [dict(name="登记甲",startedAt=iso(100),heartbeatAt=iso(10)),
               dict(name="登记乙",startedAt=iso(3),heartbeatAt=iso(3))]
    if stale:
        workers.append(dict(id=_PRIVATE,startedAt=iso(800),heartbeatAt=iso(800)))
    sessions = [dict(state="running") for _ in range(running)]
    if stale:
        sessions.append(dict(state="active",title="独立测试活动",lastActivityAt=iso(21)))
    docs = dict(sessions=dict(generatedAt=iso(20),counts=counts,sessions=sessions),
                feed=dict(updatedAt=iso(150) if stale else stamp,dataStatus=dict(running=running)),
                mirror=dict(generatedAt=iso(20),counts=counts),
                snapshot=dict(generatedAt=stamp,working=dict(sessionsRunning=running)),
                published=dict(generatedAt=stamp),snapshotLoop=dict(lastOkAt=stamp),
                workers=dict(workers=workers))
    paths = {key:samples/(key+".json") for key in docs}
    for key,doc in docs.items():
        paths[key].write_text(json.dumps(doc))
    writers = [(745621,_PRIVATE),(745622,_PRIVATE)] if stale else []
    report = probe(paths,writers,now=now,max_age=120)
    feed, = [c for c in report["checks"] if c["name"]=="feed"]
    assert feed["level"]==("alarm" if stale else "ok")
    pair, = [c for c in report["checks"] if c["name"]=="workersVsSessions"]
    assert [pair[k] for k in ("sessionsRunning","workersRunningAsof","workersRunning")]==[running,1,2]
    (root/"freshness-live.json").write_text(json.dumps(report,ensure_ascii=False))
    # A separate, later collector snapshot, not a substitute for the probe's clock.
    (root/"sessions-live.json").write_text(json.dumps(dict(
        schema="console-sessions-live/v1",generatedAt=iso(7),counts=dict(running=2,active=1),
        sessions=[dict(state=k,title=_PRIVATE) for k in ("running","active","running","unverified")])))
    # Old getQueue may cap entries, has no clock and can repeat queued as running.
    (root/"queue.json").write_text(json.dumps(dict(running=745623,entries=[
        dict(id=str(i),status=k,roomStatus=r,text=_PRIVATE) for i,(k,r) in enumerate(
            [("delivered","pending"),("queued",None),("queued",None),("delivered","done"),("sending",None)])])))
    lines = {k:dict(ok=True,state="RUNNING",heartbeatAt=stamp,fails=0) for k in _LINES}
    lines["sse"].update(healthzOk=True,heartbeatOk=not stale,lastError=_PRIVATE)
    (root/"watchdog-status.json").write_text(json.dumps(
        dict(schema="console-watchdog/v1",ok=True,at=stamp,lines=lines)))


def _stream(ui):
    p=ui.p
    tools=ui.ctx.new_cdp_session(p)
    tools.send("Network.enable")
    sync=[]
    def observed(event):
        if event["eventName"]=="dialogue-sync" and event["data"]=="{}":
            sync.append(time.monotonic())
    def wait_for_sync(count):
        until=time.monotonic()+40
        while len(sync)<count and time.monotonic()<until:
            p.wait_for_timeout(125)
        assert len(sync)==count
    tools.on("Network.eventSourceMessageReceived",observed)
    try:
        p.reload(wait_until="commit")
        ui.btn("和Muse对话").wait_for()
        wait_for_sync(1)
        started=time.monotonic()
        with p.expect_event("requestfailed",predicate=lambda r:r.resource_type=="eventsource") as lost:
            tools.send("Page.stopLoading")
        assert lost.value.failure=="net::ERR_ABORTED"
        # No reload or manual reconnection after the interruption.
        wait_for_sync(2)
        ui.row.update(sseRecoverySeconds=round(sync[-1]-started,2),fullSyncs=len(sync))
        ui.btn("和Muse对话").wait_for()
    finally:
        tools.detach()


def watchloop(ui):
    p=ui.p
    root=ui.home/"watchloop"
    assert root.resolve(strict=True)==root and root.is_dir()
    if ui.fresh:
        assert not list(root.iterdir())
        _reports(ui.home,root,stale=True)
        _stream(ui)
    def nav(label):
        ui.tap("菜单与对话")
        p.get_by_label("搜索工作台").fill(label)
        p.locator(".drawer-results").get_by_text(label,exact=True).click()
    def operation(response,op):
        return (response.url.endswith("/dialogue/sources") and response.request.method=="POST" and
                response.request.post_data_json.get("op")==op)
    def payload(response):
        assert response.ok
        data=response.json()
        assert not data["actionAllowed"] and not data["liveDispatch"]
        assert _PRIVATE not in str(data) and str(ui.home) not in str(data)
        assert all(marker not in str(data) for marker in ("登记甲","登记乙","独立测试活动","745621","745622","745623"))
        return data
    def status(cycle):
        until=time.monotonic()+72
        while time.monotonic()<until:
            event=p.wait_for_event("response",predicate=lambda r:operation(r,"status"),
                                   timeout=max(1,int(1000*(until-time.monotonic()))))
            data=payload(event)
            if data["monitor"]["cycles"]>=cycle:
                return data
        raise AssertionError("后台保鲜未完成预期轮次")
    health=p.get_by_role("region",name="数据新鲜度",exact=True)
    numbers=health.get_by_role("list",name="各来源运行数")
    def counts(view,stale):
        rows={r["key"]:r["counts"] for r in view["rows"] if "counts" in r}
        assert rows["probe"]==dict(sessionsRunning=3 if stale else 1,workersRunningAsof=1,
            workersRunning=2,writers=2 if stale else 0,expired=1 if stale else 0,**({"unmatched":1} if stale else {}))
        assert rows["queue"]["running"]==1 and rows["queue"]["queued"]==2 and rows["queue"]["delivered"]==1
        assert rows["sessions"]["running"]==2 and rows["sessions"]["active"]==1
        assert "745623" not in str(rows) and _PRIVATE not in str(rows)
        expect(health).to_contain_text("会话比同刻在岗多 2" if stale else "同刻数字相同")
        health.locator("summary").filter(has_text="运行数核对").click()
        expect(numbers).to_contain_text("会话在跑 3 · 同刻在岗 1" if stale else "会话在跑 1 · 同刻在岗 1")
        expect(numbers).to_contain_text("巡检时在岗 2")
        expect(numbers).to_contain_text("在跑 2 · 有活动 1 · 尚未核实 1")
        expect(numbers).to_contain_text("在跑 1 · 排队中 2 · 发送中 1 · 已送到 1")
        expect(numbers).to_contain_text("未提供采集时间")
        if stale:
            expect(numbers).to_contain_text("未匹配的活动 1")
        numbers.evaluate("el=>el.scrollIntoView({block:'center'})")
        ui.shot("running-gap" if stale else "running-aligned")
        health.locator("summary").filter(has_text="运行数核对").click()
        ui.row.update(sameTimeGap=2 if stale else 0,queueByEntry=True,workerPrivacy=True)
    nav("数据新鲜度")
    expect(ui.btn("开启本机保鲜",health)).to_be_visible(timeout=45000)
    if not ui.fresh:
        view=ui.api("dialogue/sources")
        assert not view["monitor"]["active"] and not view["monitor"]["cycles"] and not view["history"]
        expect(health.locator(".sw-path")).to_contain_text("按原报告推算均未超限")
        counts(view,False)
        ui.row.update(restartedInactive=True,historyCleared=True)
        ui.shot("after-restart")
        return
    expect(health.locator(".sw-push")).to_contain_text("工作台推送已恢复连接")
    expect(health.locator(".sw-push")).to_contain_text("心跳停止")
    expect(health.locator(".sw-path")).to_contain_text("动态 推算已超限")
    counts(ui.api("dialogue/sources"),True)
    health.locator("summary").filter(has_text="数据时效与一致性检查明细").click()
    stages=health.get_by_role("list",name="会话到发布的五段时效")
    expect(stages.locator("li")).to_have_count(5)
    expect(stages.locator("li").nth(1)).to_contain_text("巡检时异常")
    stages.scroll_into_view_if_needed()
    ui.shot("expired-feed")
    with p.expect_response(lambda r:operation(r,"start")) as started:
        ui.tap("开启本机保鲜",health)
    start=payload(started.value)["monitor"]
    assert start["active"] and start["cycles"]==1 and start["intervalSec"]==30
    seen=[]
    def reads(request):
        if request.url.endswith("/dialogue/sources"):
            seen.append(request.post_data_json.get("op") if request.method=="POST" else "GET")
    p.on("request",reads)
    moved=ui.home/"temporarily-offline"
    identity=root.stat()
    try:
        # Between start and recovery the page only observes completed passes.
        # Leave the same directory offline for a real background deadline.
        root.rename(moved)
        missing=status(2)
        assert missing["error"] and not any(missing[k] for k in ("rows","lines","checks","history","search"))
        assert missing["monitor"]["active"] and missing["monitor"]["failures"]>=1
        expect(health).to_contain_text("下一轮将重试")
        expect(health.locator(".sw-path")).to_have_count(0)
        expect(health.locator("summary").filter(has_text="运行数核对")).to_have_count(0)
        ui.shot("offline")
        _reports(ui.home,moved,stale=False)
        expected={f.name:f.read_bytes() for f in moved.iterdir()}
        moved.rename(root)
        assert root.stat().st_ino==identity.st_ino
        restored=status(missing["monitor"]["cycles"]+1)
        health_at=restored["monitor"]
        assert health_at["active"] and not health_at["failures"] and health_at["scope"]==start["scope"]
        assert health_at["lastAt"]==health_at["lastOkAt"]==health_at["recoveredAt"]==restored["readAt"]
        assert health_at["lastAt"]>missing["monitor"]["lastAt"]>start["lastAt"]
        expect(health).to_contain_text("恢复读取")
        expect(health.locator(".sw-push")).to_contain_text("旧版推送线路在巡检时通过")
        expect(health.locator(".sw-path")).to_contain_text("按原报告推算均未超限")
        expect(health).to_contain_text("共 10 条线路，0 条需核对")
        expect(health).to_contain_text("共 16 项，6 项需核对")
        counts(restored,False)
        ui.row["originalGap"]=2
        assert seen and set(seen)=={"status"}
        assert {f.name:f.read_bytes() for f in root.iterdir()}==expected
        assert _PRIVATE not in health.text_content()
        ui.shot("recovered")
    finally:
        p.remove_listener("request",reads)
        if moved.exists() and not root.exists():
            moved.rename(root)
    with p.expect_response(lambda r:operation(r,"stop")) as stopped:
        ui.tap("停止本机保鲜",health)
    assert not payload(stopped.value)["monitor"]["active"]
    ui.tap("返回",p.locator(".room-device"))
    p.locator(".room-trace .org-forward").filter(has_text="活动与用量").click()
    timeline=p.locator(".room-activity .member-audit")
    timeline.locator("summary").first.click()
    with p.expect_response(lambda r:r.url.endswith("/dialogue/audit") and
                           r.request.post_data_json.get("kind")=="inspection") as events:
        timeline.get_by_label("审计类型").select_option("inspection")
    page=events.value.json()
    assert not page["partial"] and not page["actionAllowed"] and _PRIVATE not in str(page)
    assert all(r["source"]=="session" and r["kind"]=="inspection" for r in page["rows"])
    roots=[r for r in page["rows"] if r["title"]=="快照目录 · 巡检变化"]
    assert [r["at"] for r in roots]==[health_at["lastAt"],missing["monitor"]["lastAt"]]
    assert [r["detail"] for r in roots]==["从「中断」变为「正常」。","从「正常」变为「中断」。"]
    timeline.locator(".ma-event").filter(has_text="快照目录").first.locator("summary").click()
    expect(timeline).to_contain_text("从「中断」变为「正常」。")
    ui.shot("recovery-events")
    ui.row.update(backgroundCycles=health_at["cycles"],automaticReads=seen,
                  recoveryMs=health_at["lastAt"]-missing["monitor"]["lastAt"],sameDirectory=True,
                  inspectedStages=5,readOnly=True,verifiedAudit=True,oldSseConflict=True)
