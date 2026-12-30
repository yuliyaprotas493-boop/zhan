"""Check local availability in two isolated installs. A blocked check is never pairing."""
import re
from time import monotonic

from playwright.sync_api import expect
from zhan_organization_cases_links import another


def rtc(ui):
    def collect(owner, action, label):
        area = owner.p.get_by_role("region", name="设备互传")
        blocked = area.get_by_role("status").filter(has_text=re.compile(
            r"^(本机浏览器没有提供同网地址|等待本机同网地址超时)"))
        code = area.get_by_label(label, exact=True)
        start = monotonic()
        owner.tap(action, area)
        expect(code.or_(blocked)).to_be_visible(timeout=18000)
        owner.row["gatherMs"] = round((monotonic() - start) * 1000)
        expect(area.locator("input[type=file],.dt-ready")).to_have_count(0)
        if code.is_visible():
            owner.row["localAddresses"] = "available"
            return code.input_value()
        owner.row["localAddresses"] = "timeout" if "超时" in blocked.inner_text() else "none"
        expect(area.locator("textarea,.dt-match")).to_have_count(0)
        owner.shot("direct-unavailable")
        owner.tap("改用离线文件互传", area)
        offline = owner.p.get_by_role("region", name="离线互传")
        expect(owner.btn("我要收文件", offline)).to_be_visible()
        expect(offline.get_by_role("link")).to_have_count(0)
        owner.row["offlineAvailable"] = True
        owner.tap("返回设备互传", offline)
        expect(owner.btn("发起配对", area)).to_be_visible()
        return None

    ui.row.update(paired=False, disconnected=False)
    with another(ui) as peer:
        for owner in (ui, peer):
            owner.menu("设备互传")
        # Never save or print an invitation, reply, address or comparison code.
        invitation = collect(ui, "发起配对", "本机邀请")
        if invitation is None:
            if collect(peer, "发起配对", "本机邀请"):
                peer.tap("断开并清空")
            ui.row["rtcOutcome"] = "unavailable"
            return
        peer.tap("我收到了邀请")
        peer.p.get_by_label("对方的邀请").fill(invitation)
        answer = collect(peer, "生成回应", "本机回应")
        if answer is None:
            ui.tap("断开并清空")
            ui.row["rtcOutcome"] = "unavailable"
            return
        ui.p.get_by_label("对方的回应").fill(answer)
        ui.tap("连接对方")
        for owner in (ui, peer):
            expect(owner.p.locator(".dt-match")).to_be_visible(timeout=30000)
        assert ui.p.locator(".dt-match").inner_text() == peer.p.locator(".dt-match").inner_text()
        ui.tap("两边一致，确认配对")
        for owner in (ui, peer):
            expect(owner.p.get_by_label("选择互传文件")).to_have_count(0)
        peer.tap("两边一致，确认配对")
        for owner in (ui, peer):
            expect(owner.p.locator(".dt-ready")).to_be_visible(timeout=20000)
            expect(owner.p.get_by_label("选择互传文件")).to_have_count(1)
        ui.row.update(paired=True, rtcOutcome="paired")
        ui.tap("断开并清空")
        for owner in (ui, peer):
            expect(owner.btn("发起配对")).to_be_visible(timeout=20000)
            expect(owner.p.locator(".dt-match,.dt-ready")).to_have_count(0)
            expect(owner.p.get_by_label("选择互传文件")).to_have_count(0)
        ui.row["disconnected"] = True
        ui.shot("disconnected")
