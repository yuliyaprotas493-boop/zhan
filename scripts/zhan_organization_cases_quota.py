"""No account or connector. Check disabled live controls and seven synthetic snapshots."""
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
from playwright.sync_api import expect


def _seven(ui,live,area):
    # Run the exact provider list shown by the installed UI, with connector
    # access deliberately disabled and an isolated HOME. Never run a shell.
    p=ui.p
    ui.tap("查看七项订阅",live)
    panel=live.get_by_role("region",name="七项订阅接入情况")
    expect(panel.locator("dt")).to_have_count(7)
    expect(panel.get_by_text("本次未开启",exact=True)).to_have_count(6)
    expect(panel).to_contain_text("请在客户端核对")
    expect(panel.get_by_role("button",name=re.compile("^查询已开启的"))).to_have_count(0)
    panel.get_by_label("GLM 地区").select_option("glm-cn")
    panel.get_by_label("MiniMax 地区").select_option("minimax-io")
    sources=["minimax-io","glm-cn","opencode-go","qoder-cn","qoder","zcode","kimi"]
    cmd=shlex.split(panel.locator("code").inner_text())
    assert cmd[:4]==["python3","-IB","tools/zhan_quota_snapshot.py","--read-once"]
    assert cmd[4:-2:2]==["--provider"]*7 and cmd[5:-2:2]==sources and cmd[-2]=="--output"
    assert cmd[-1]=="$HOME/zhan-quota-$(date +%s)/quota-live.json"
    panel.locator("dl").evaluate("d=>d.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("seven")
    ui.tap("GLM 国内版",panel)
    expect(live.get_by_label("订阅平台")).to_have_value("glm-cn")
    ui.tap("查询订阅额度",live)
    tmp=ui.home/("seven-"+ui.row["phase"])
    tmp.mkdir(mode=0o700)
    tool=Path(ui.app).parent/"tools"/"zhan_quota_snapshot.py"
    output=tmp/"missing"/"quota-live.json"
    proc=subprocess.run([sys.executable,"-IB",tool,*cmd[3:-1],output],cwd=tmp,timeout=15,
      env=dict(HOME=str(tmp),PATH=os.defpath,CONNECTOR_PROXY_BIN="disabled"),capture_output=True)
    assert proc.returncode==1 and stat.S_IMODE(output.stat().st_mode)==0o600
    data=json.loads(output.read_text())
    assert len(data["providers"])==len(data["pending"])==7
    assert all(r["ok"] is False and not r["lanes"] and
        r["status"]==("unsupported" if r["provider"]=="zcode" else "unavailable") for r in data["providers"])
    ui.tap("接入旧版快照",area)
    with p.expect_file_chooser() as chooser:
        ui.tap("选择快照文件",area)
    chooser.value.set_files(output)
    snapshot=area.get_by_role("region",name="额度快照")
    expect(snapshot).to_contain_text("暂无独立查询入口",timeout=30000)
    expect(snapshot.get_by_text("当前环境缺少可用的只读连接器",exact=True)).to_have_count(6)
    assert "剩余" not in snapshot.inner_text()
    snapshot.scroll_into_view_if_needed()
    ui.shot("unavailable")
    ui.tap("断开本批",area)
    expect(snapshot).to_have_count(0)
    ui.row.update(compatSources=sources,pending=len(data["pending"]),zeroAccountReads=True)

    team=area.get_by_role("region",name="组织额度副本")
    team.locator("summary").click()
    def quota(used,limit):
        return dict(quotaSummary=dict(usedValue=used,limitValue=limit,unit="credits"))
    record=dict(userId="SYNTHETIC-NOT-DISPLAYED",lastResetAt="2026-03-01T00:00:00Z",
         nextResetAt="2026-04-01T00:00:00Z",planQuota=quota(350.5,1000),
         resourcePackageQuota=quota(100,500),totalQuota=quota(450.5,1500),sharedQuota=quota(200,1000))
    for index,status in enumerate(("active","restricted")):
        src=tmp/(status+".json")
        src.write_text(json.dumps(dict(record,status=status)))
        copy=tmp/status/"qoder-team.json"
        run=subprocess.run([sys.executable,"-IB",tool,"--input-qoder-team",src,"--output",copy],
                           cwd=tmp,timeout=10,env=dict(HOME=str(tmp),PATH=os.defpath),capture_output=True)
        assert run.returncode==index and "SYNTHETIC" not in copy.read_text()
        with p.expect_file_chooser() as chooser:
            ui.tap("选择组织用量副本",team)
        chooser.value.set_files(copy)
        expect(team).to_contain_text("原件没有采集时间")
        if not index:
            for text in ("已用 450.5 · 上限 1500","已用 200 · 上限 1000","单列，不计入成员合计"):
                expect(team).to_contain_text(text)
            assert "650.5" not in team.inner_text()
        else:
            expect(team).to_contain_text("当时组织已限制")
            expect(team).not_to_contain_text("450.5")
        assert "SYNTHETIC" not in team.inner_text()
        team.get_by_role("status").evaluate("d=>d.scrollIntoView({block:'center',behavior:'instant'})")
        ui.shot("team-"+status)
    team.locator("summary").click()
    expect(team).not_to_contain_text("当时组织已限制")
    ui.row.update(teamHistorical=True,sharedSeparate=True,restrictedHidesPrevious=True)


def quotaaccess(ui):
    p = ui.p
    checks = []
    def observe(request):
        if request.method=="POST" and request.url.endswith("/dialogue/funding"):
            body = request.post_data_json
            if body.get("op")=="quota":
                checks.append(body)
    p.on("request",observe)
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("额度与费用")
    p.locator(".drawer-results").get_by_text("额度与费用",exact=True).click()
    area = p.get_by_role("region",name="旧版额度与费用")
    expect(area).to_contain_text("尚未读入",timeout=35000)
    live = area.get_by_role("region",name="查询订阅额度")
    assert not checks
    ui.tap("查询订阅额度",live)
    expect(live).to_contain_text("本次未开启",timeout=30000)
    label = live.get_by_label("订阅平台")
    for name in ("minimax","minimax-io","glm","glm-cn","opencode-go","qoder","qoder-cn","kimi","zcode"):
        label.select_option(value=name)
        expect(live).to_contain_text("暂不支持" if name=="zcode" else "本次未开启")
        expect(ui.btn("向平台查询一次",live)).to_have_count(0)
        expect(live.locator("input")).to_have_count(0)
    label.select_option(value="minimax")
    live.locator("summary").click()
    expect(live).to_contain_text("M Plan")
    expect(live.locator("code")).to_contain_text("--prompt-key --provider minimax --output")
    expect(live.locator("code")).to_contain_text("$HOME/zhan-quota-")
    live.scroll_into_view_if_needed()
    ui.shot("no-account")
    label.select_option(value="glm-cn")
    live.locator("summary").click()
    expect(live).to_contain_text("GLM Coding Plan")
    expect(live.locator("code")).to_contain_text("--provider glm-cn ")
    label.select_option(value="qoder")
    live.locator("summary").click()
    expect(live.locator("code")).to_have_count(0)
    _seven(ui,live,area)
    fixture = dict(fetched_at=datetime.now(timezone.utc).isoformat(),pending={"qoder-cn":"NEVER-SHOW"},
        providers=[dict(provider="minimax",ok=True,lanes=[dict(remain_5h_pct=0,remain_week_pct=41)]),
                   dict(provider="glm",ok=True,lanes=[dict(unit=6,percentage=16)]),
                   dict(provider="opencode-go",ok=True,lanes=[dict(window="weekly",used_pct=32)]),
                   dict(provider="qoder",ok=True,lanes=[dict(window="credits",remaining=50)]),
                   dict(provider="qoder-cn",ok=False,status="pending_registration"),
                   dict(provider="kimi",ok=True,lanes=[dict(window="limit_7d",used_ratio=.25)]),
                   dict(provider="zcode",ok=True,lanes=[dict(remaining=12)])])
    if not ui.btn("选择快照文件",area).is_visible():
        ui.tap("接入旧版快照",area)
    with p.expect_file_chooser() as files:
        ui.tap("选择快照文件",area)
    files.value.set_files(dict(name="quota-live.json",mimeType="application/json",buffer=json.dumps(fixture).encode()))
    snapshot = area.get_by_role("region",name="额度快照")
    for text in ("MiniMax","剩余 0%","GLM","剩余 84%，已用 16%","OpenCode Go","剩余 68%，已用 32%",
                 "Qoder 国内版","待登记只读凭证","剩余 50","Kimi","剩余 75%，已用 25%","ZCode","剩余 12"):
        expect(snapshot).to_contain_text(text,timeout=30000)
    assert "NEVER-SHOW" not in area.inner_text()
    snapshot.scroll_into_view_if_needed()
    ui.shot("synthetic-snapshot")
    ui.tap("重新读取快照",area)
    expect(snapshot).to_contain_text("剩余 84%",timeout=30000)
    ui.tap("断开本批",area)
    expect(area).to_contain_text("尚未读入",timeout=30000)
    expect(snapshot).to_have_count(0)
    # Imported reset windows have the same units and region labels as live reads.
    # Leave the document visible while one of the two windows expires.
    if not ui.btn("选择快照文件",area).is_visible():
        ui.tap("接入旧版快照",area)
    with p.expect_file_chooser() as files:
        ui.tap("选择快照文件",area)
    dt=datetime.now(timezone.utc)
    fixture=dict(fetched_at=dt.isoformat(),providers=[
        dict(provider="minimax",source="minimax-io",ok=True,status="ok",
             lanes=[dict(remain_5h_pct=37,reset_5h=(dt-timedelta(seconds=3)).isoformat(),unlimited_week=True)]),
        dict(provider="glm",source="glm-cn",ok=True,status="ok",lanes=[
             dict(type="TIME_LIMIT",percentage=8,unit=6,next_reset_time=(dt+timedelta(seconds=4)).isoformat())])])
    files.value.set_files(dict(name="quota-live.json",mimeType="application/json",buffer=json.dumps(fixture).encode()))
    for text in ("MiniMax 国际","无此限制","GLM 国内 工具调用","剩余 92%，已用 8%"):
        expect(snapshot).to_contain_text(text)
    expect(snapshot).not_to_contain_text("37%")
    expect(snapshot.get_by_text("此期已结束",exact=True)).to_have_count(2,timeout=15000)
    expect(snapshot).not_to_contain_text("92%")
    snapshot.scroll_into_view_if_needed()
    ui.shot("ended")
    ui.tap("断开本批",area)
    expect(snapshot).to_have_count(0)
    ui.row.update(expiredWindowsCleared=2,regionChecked=True,manualSourcesSeparated=True)
    assert checks and all(item==dict(op="quota") for item in checks)
    ui.row.update(offlineQuotaChecks=len(checks),syntheticProviders=7,providerQueries=0,realSubscriptionsVerified=False)


def quotaseries(ui):
    p=ui.p
    series=[]
    def observe(response):
        if response.request.method=="POST" and response.url.endswith("/dialogue/funding"):
            payload=response.request.post_data_json
            if payload.get("op")=="quota" and payload.get("action"):
                series.append((payload,response.status))
    p.on("response",observe)
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("额度与费用")
    p.locator(".drawer-results").get_by_text("额度与费用",exact=True).click()
    live=p.get_by_role("region",name="查询订阅额度")
    ui.tap("查询订阅额度",live)
    expect(ui.btn("向平台查询一次",live)).to_be_visible(timeout=25000)
    ui.tap("查看七项订阅",live)
    panel=live.get_by_role("region",name="七项订阅接入情况")
    expect(panel.get_by_text("已开启，尚未查询",exact=True)).to_have_count(6)
    assert not series
    panel.get_by_label("GLM 地区").select_option("glm-cn")
    panel.get_by_label("MiniMax 地区").select_option("minimax-io")
    ui.tap("查询已开启的 6 项",panel)
    pending="本机没有可用的 Muse 连接器"
    expect(panel.locator("dd").filter(has_text=pending)).to_have_count(6,timeout=65000)
    expected=["minimax-io","glm-cn","opencode-go","qoder-cn","qoder","kimi"]
    assert [r["source"] for r,status in series]==expected
    assert len({r["expected"] for r,status in series})==6
    assert all(status==200 and r["action"]=="read" for r,status in series)
    assert "剩余" not in panel.inner_text()
    panel.locator("dl").evaluate("d=>d.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("offline-series")
    ui.tap("MiniMax 国际版",panel)
    expect(live).to_contain_text(pending)
    ui.tap("清除本机读数",live)
    expect(ui.btn("向平台查询一次",live)).to_be_visible(timeout=18000)
    assert len(series)==7 and series[-1][0]["source"]=="minimax-io" and series[-1][0]["action"]=="clear"
    ui.tap("查看七项订阅",live)
    expect(panel.get_by_label("MiniMax 地区")).to_have_value("minimax-io")
    expect(panel.get_by_label("GLM 地区")).to_have_value("glm-cn")
    expect(panel.locator("dd").filter(has_text=pending)).to_have_count(5)
    expect(panel.get_by_text("已开启，尚未查询",exact=True)).to_have_count(1)
    assert len(series)==7
    # Hold only the first real request until the user clicks Stop. Its original
    # body and the server's response go through unchanged.
    halted=[]
    def pause_first(route):
        try:
            req=route.request
            if not halted and req.method=="POST" and req.post_data_json.get("action")=="read":
                ui.tap("查完当前项后停止",panel)
                halted.append(True)
        finally:
            route.continue_()
    p.route("**/dialogue/funding",pause_first)
    try:
        ui.tap("查询已开启的 6 项",panel)
        expect(live).to_contain_text("本次核对了 1/6 项，余下项目未查询。",timeout=20000)
        expect(panel.locator("dd").filter(has_text=pending)).to_have_count(6)
        assert halted and len(series)==8 and series[-1][0]["source"]=="minimax-io" and series[-1][1]==200
        panel.get_by_role("status").filter(has_text="已停止").evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
        ui.shot("stopped")
    finally:
        p.unroute("**/dialogue/funding",pause_first)
    ui.row.update(stoppedAt=1,checked=expected,pending=6,connectorDisabled=True,providerQueries=0,
                  noGuessedBalance=True,readOnce=True,cleared=1,confirmedReset=not ui.fresh)
