"""No account or connector. Check disabled live controls and seven synthetic snapshots."""
from datetime import datetime,timezone,timedelta
import json
from playwright.sync_api import expect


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
    ui.tap("查询订阅额度",live)
    fixture = dict(fetched_at=datetime.now(timezone.utc).isoformat(),pending={"qoder-cn":"NEVER-SHOW"},
        providers=[dict(provider="minimax",ok=True,lanes=[dict(remain_5h_pct=0,remain_week_pct=41)]),
                   dict(provider="glm",ok=True,lanes=[dict(unit=6,percentage=16)]),
                   dict(provider="opencode-go",ok=True,lanes=[dict(window="weekly",used_pct=32)]),
                   dict(provider="qoder",ok=True,lanes=[dict(window="credits",remaining=50)]),
                   dict(provider="qoder-cn",ok=False,status="pending_registration"),
                   dict(provider="kimi",ok=True,lanes=[dict(window="limit_7d",used_ratio=.25)]),
                   dict(provider="zcode",ok=True,lanes=[dict(remaining=12)])])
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
