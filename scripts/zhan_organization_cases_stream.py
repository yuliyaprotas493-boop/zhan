"""浏览器主动取消流后，工作台必须自动重新连接并核对缺失的笔记。"""
from time import monotonic

from playwright.sync_api import expect


def _write(page, messages):
    # Each write is a real same-origin submission from the other tab. While the
    # shared SSE is down the workbench temporarily hides the composer in both tabs.
    return page.evaluate("""async messages => {
        const path = "/api/stage-e/dialogue";
        const {rooms:[{id:room,kind,title,people,revision}]} = await (await fetch(path)).json();
        let current = revision;
        for (const text of messages) {
            const response = await fetch(path, {method:"POST",headers:{"Content-Type":"application/json"},
                body: JSON.stringify({room,kind,title,people,revision:current,mode:"note",text,
                    quote:null,to:null,requestId:crypto.randomUUID()})});
            if (!response.ok) throw new Error("本机笔记登记失败");
            const last = (await response.json()).turns.at(-1);
            if (last.turn !== ++current || last.text !== text) throw new Error("笔记回执不符");
        }
        return current;
    }""", messages)


def stream(ui):
    messages = ["断线前核对会议时间"] + ["会议记录第 %02d 条" % n for n in range(2, 4)]
    page = ui.p
    bubbles = ui.log.locator(".room-balloon")
    if not ui.fresh:
        ui.start_chat()
        expect(bubbles).to_have_text(messages, timeout=20000)
        ui.shot("stream-restart")
        return

    hints, requests, cursors = [], [], []
    devtools = ui.ctx.new_cdp_session(page)
    devtools.send("Network.enable")

    def observe(event):
        if event["eventName"].startswith("dialogue"):
            hints.append((event["eventName"], event["eventId"], event["data"] == "{}"))

    def requested(request):
        if request.resource_type == "eventsource":
            requests.append(monotonic())

    def sent(event):
        # Chromium adds Last-Event-ID after Playwright emits its request event.
        if any(key.lower() == "last-event-id" for key in event["headers"]):
            cursors.append(True)

    devtools.on("Network.eventSourceMessageReceived", observe)
    devtools.on("Network.requestWillBeSentExtraInfo", sent)
    page.on("request", requested)
    page.reload(wait_until="commit")
    ui.btn("和Muse对话").wait_for()
    writer = ui.ctx.new_page()
    writer.on("pageerror", lambda exc: ui.row["errors"].append(type(exc).__name__))
    try:
        writer.goto(ui.origin+"/stage-e-genui.html", wait_until="commit")
        writer.get_by_role("button", name="和Muse对话", exact=True).first.click()
        writer.get_by_role("textbox", name="对话草稿").fill(messages[0])
        writer.get_by_role("button", name="存为本机笔记", exact=True).first.click()
        expect(page.locator(".org-home")).to_contain_text(messages[0], timeout=15000)
        ui.start_chat()
        expect(bubbles).to_have_text(messages[:1])
        epoch = hints[0][1].split(".")[0]
        assert hints == [("dialogue-sync", epoch+".0", True), ("dialogue", epoch+".1", True)]
        # stopLoading cancels EventSource outright. Chromium will not automatically
        # retry this object, so recovery requires the app's 20s new-source timer.
        started = monotonic()
        with page.expect_event("requestfailed", predicate=lambda req: req.resource_type == "eventsource") as lost:
            devtools.send("Page.stopLoading")
        assert lost.value.failure == "net::ERR_ABORTED"
        assert _write(writer, messages[1:]) == len(messages)
        assert len(hints) == 2 and len(requests) == 1
        assert not ui.log.get_by_text(messages[-1]).count()
        ui.shot("stream-stopped")
        expect(bubbles).to_have_text(messages, timeout=35000)
        ui.shot("stream-reconnected")
        assert len(requests) == 2 and not cursors
        assert hints[2:] == [("dialogue-sync", epoch+".3", True)]
        ui.row.update(reconnectedSeconds=round(requests[1]-started, 2), fullSync=True, missed=2)
        assert ui.row["posts"].count("dialogue") == len(messages)
        ui.leave()
        ui.menu("设备与存储")
        counters = page.locator(".room-device section").filter(has_text="实时推送")
        expect(counters.locator("dd")).to_have_count(6)
        assert counters.locator("dd").all_text_contents()[2:] == ["1 次", "1 次", "0 次", "2 次"]
        ui.shot("stream-counters")
    finally:
        writer.close()
        devtools.detach()


def freeze(ui):
    """An inactive real Chromium tab must not keep the active tab waiting for the SSE lock."""
    messages=["首次打开清单","第二窗口接管","原窗口接回"]
    page=ui.p
    if not ui.fresh:
        ui.start_chat()
        expect(ui.log.locator(".room-balloon")).to_have_text(messages,timeout=40000)
        ui.shot("persisted")
        return

    active,standby=page,ui.ctx.new_page()
    received=[[],[]]
    opened=[]
    ui.row.update(owners=opened,events=received)
    tools=[ui.ctx.new_cdp_session(t) for t in (active,standby)]
    for n,t in enumerate((active,standby)):
        tools[n].send("Network.enable")
        tools[n].on("Network.eventSourceMessageReceived",lambda e,n=n:received[n].append(
            e["eventName"]) if e["eventName"].startswith("dialogue") else None)
        def track(req,n=n):
            if req.resource_type=="eventsource":
                opened.append(n)
        t.on("request",track)

    def connections(t,pending):
        t.wait_for_function("""async pending=>{
          const {held,pending:waiting}=await navigator.locks.query()
          const same=l=>l.name==="zhan.stage-e.events.v1"
          return held.filter(same).length===1 && waiting.filter(same).length===pending
        }""",arg=pending, timeout=35000)

    def handoff(old,target,n):
        owner=(active,standby)[old]
        observe_freeze(owner)
        target.bring_to_front()
        owner.wait_for_function("()=>document.hidden",polling=200,timeout=12000)
        start=monotonic()
        with target.expect_request(lambda req:req.resource_type=="eventsource",timeout=35000):
            tools[old].send("Page.setWebLifecycleState",{"state":"frozen"})
        connections(target,0)
        ui.row.setdefault("switchSeconds",[]).append(round(monotonic()-start,3))
        assert _write(target,[messages[n]])==n+1
        expect(target.get_by_role("log",name="消息记录").locator(".room-balloon")).to_have_text(messages[:n+1],timeout=40000)
        tools[old].send("Page.setWebLifecycleState",{"state":"active"})
        ui.row.setdefault("lifecycle",[]).append(verified_resume(owner))
        connections(target,1)

    try:
        page.bring_to_front()
        with page.expect_request(lambda req:req.resource_type=="eventsource"):
            page.reload(wait_until="commit")
        ui.btn("和Muse对话").wait_for()
        ui.start_chat()
        ui.inp.fill(messages[0])
        ui.tap("存为本机笔记")
        expect(ui.log.locator(".room-balloon")).to_have_text(messages[:1],timeout=25000)
        standby.on("pageerror", lambda exc: ui.row["errors"].append(type(exc).__name__))
        standby.bring_to_front()
        standby.goto(ui.origin+"/stage-e-genui.html",wait_until="commit")
        standby.get_by_role("button",name="和Muse对话",exact=True).first.click()
        other=standby.get_by_role("log",name="消息记录").locator(".room-balloon")
        expect(other).to_have_text(messages[:1],timeout=25000)
        connections(standby,1)
        assert opened==[0]
        handoff(0,standby,1)
        page.bring_to_front()
        expect(ui.log.locator(".room-balloon")).to_have_text(messages[:2],timeout=35000)
        ui.shot("recovered")
        handoff(1,page,2)
        standby.bring_to_front()
        expect(other).to_have_text(messages,timeout=35000)
        page.bring_to_front()
        ui.shot("restored")
        assert opened==[0,1,0] and ui.row["posts"].count("dialogue")==3
        assert [r.count("dialogue-sync") for r in received]==[2,1]
        assert [r.count("dialogue") for r in received]==[2,1]
        ui.row.update(owners=opened,events=received,distinct=3)
    finally:
        for t in tools:
            t.send("Page.setWebLifecycleState",{"state":"active"})
            t.detach()
        standby.close()


def observe_freeze(page):
    # Playwright's focus emulation can keep both tabs visible. Never count
    # a successful protocol command as evidence that a tab actually froze.
    page.evaluate("""()=>{window.lifecycleLog=[];
      for (const ev of ['freeze','resume'])
        document.addEventListener(ev,()=>lifecycleLog.push([ev,document.hidden]))}""")


def verified_resume(page):
    page.wait_for_function("()=>lifecycleLog.some(([kind])=>kind==='resume')",timeout=20000,polling=200)
    events=page.evaluate("lifecycleLog")
    assert [e[0] for e in events]==["freeze","resume"] and events[0][1] is True,events
    return events


def native_lifecycle(pw,env,args,home,result,run_case,case):
    """Only the two lifecycle cases need the browser's native foreground rules."""
    import re
    import select
    import subprocess
    from tempfile import mkdtemp
    # The application runner already owns a temporary HOME. Keep the browser
    # inside it until all child processes and the restart test have exited.
    directory=mkdtemp(dir=home)
    flags=["--user-data-dir="+directory,"--no-first-run","--no-default-browser-check","--no-startup-window",
           "--disable-background-networking","--headless","--remote-debugging-port=0","--disable-sync"]
    with subprocess.Popen(["/usr/bin/chromium",*flags],env=env,cwd=directory,stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,bufsize=0) as child:
        try:
            deadline=monotonic()+90
            while child.poll() is None:
                if monotonic()>=deadline or not select.select([child.stderr],[],[],max(.1,deadline-monotonic()))[0]:
                    raise TimeoutError("隔离浏览器启动超时")
                line=child.stderr.readline().decode("utf8","replace").strip()
                match=re.fullmatch(r"DevTools listening on (ws://127[.]0[.]0[.]1:[0-9]+/devtools/browser/[-0-9a-f]+)",line)
                if match:
                    break
            else:
                raise RuntimeError("隔离浏览器未启动")
            # A new, empty default profile. Never connect to an existing browser.
            with pw.chromium.connect_over_cdp(match[1],no_defaults=True) as browser:
                result["nativeLifecycleChromium"]=browser.version
                row=dict(phase="fresh",width=args.width,passed=False,posts=[],errors=[],blocked=[],shots=[])
                result["runs"].append(row)
                run_case(browser,args,home,env,row,case,native=True)
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=30)
