"""Check local availability and exercise file limits on an explicitly paired channel."""
from hashlib import sha256
import re
from struct import pack
from time import monotonic
from zlib import compress, crc32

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


def _grayscale_png(size):
    """A real 1024 × 511 grayscale image with a variable-length PNG comment."""
    def chunk(tag, data):
        return pack(">I", len(data)) + tag + data + pack(">I", crc32(tag + data))

    header = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">IIBBBBB", 1024, 511, 8, 0, 0, 0, 0))
    scanlines = (b"\0" + bytes(range(256)) * 4) * 511
    body = chunk(b"IDAT", compress(scanlines, 0)) + chunk(b"IEND", b"")
    comment = b"Comment\0".ljust(size - len(header + body) - 12, b"x")
    raw = header + chunk(b"tEXt", comment) + body
    assert len(raw) == size
    return raw


def check_transfer_limits(ui, peer):
    """Run inside pair(), after both previous downloads were byte-checked."""
    def select(owner, name, raw):
        owner.p.get_by_label("选择互传文件").set_input_files(dict(
            name=name, mimeType="image/png" if name.endswith(".png") else "text/plain", buffer=raw))

    def verify(owner, name, raw):
        link = owner.p.get_by_role("link", name="下载原件")
        expect(link).to_be_visible(timeout=35000)
        with owner.p.expect_download() as saved:
            link.click()
        assert saved.value.suggested_filename == name
        assert saved.value.path().read_bytes() == raw
        return dict(bytes=len(raw), digest=sha256(raw).hexdigest())

    def area(owner):
        return owner.p.get_by_role("region", name="设备互传")

    send = "发给配对设备"
    image, text, tiny = _grayscale_png(512 * 1024), (b"x" * 255 + b"\n") * 1024, b"x"
    result = ui.row["transferLimits"] = dict(rejected=[])
    for owner in (ui, peer):
        owner.tap("移除副本")
    for name, raw in (("空白.txt", b""), ("超限.txt", text + b"x"), ("超限.png", _grayscale_png(len(image) + 1))):
        select(peer, name, raw)
        peer.tap(send)
        expect(area(peer)).to_contain_text("文件为空或太大")
        expect(ui.btn("接收并校验")).to_have_count(0)
        peer.tap("取消选择")
        expect(peer.btn(send)).to_have_count(0)
        result["rejected"].append(len(raw))

    # Retain both selections across a refusal. Only another explicit click may retry.
    select(ui, "标记.txt", tiny)
    select(peer, "灰阶图.png", image)
    peer.tap(send)
    ui.tap("拒绝接收")
    expect(area(peer)).to_contain_text("本次没有发送文件正文")
    expect(ui.btn(send)).to_be_visible()
    peer.tap(send)
    expect(area(ui)).to_contain_text("524,288 字节")
    ui.shot("incoming-limit")
    # Record only visible byte counters, even when the loopback transfer finishes
    # faster than Playwright's next poll. Do not touch the transport or browser policy.
    progress = area(ui).evaluate_handle("""area => {
        const values = [];
        const observer = new MutationObserver(() => {
            const bar = area.querySelector('progress[aria-label="本机接收进度"]');
            if (!bar || bar.max !== 524288 || bar.value === values.at(-1)) return;
            const bounds = bar.getBoundingClientRect();
            if (bounds.height && bounds.top >= 0 && bounds.bottom <= innerHeight &&
                bar.nextElementSibling?.innerText.includes(bar.value.toLocaleString('zh-CN') + ' / 524,288 字节'))
                values.push(bar.value);
        });
        observer.observe(area, {subtree:true, childList:true, attributes:true, attributeFilter:['value']});
        return () => { observer.disconnect(); return values; };
    }""")
    ui.tap("接收并校验")
    expect(area(peer)).to_contain_text("对方已确认收到", timeout=35000)
    result["receivedBytes"] = values = progress.evaluate("read => read()")
    progress.dispose()
    assert values == sorted(set(values)) and any(0 < n <= len(image) for n in values)
    expect(peer.btn(send)).to_have_count(0)
    expect(ui.btn("预览并选取文字")).to_have_count(0)
    ui.shot("received-limit")

    # Try to overwrite the verified image before the first download.
    select(peer, "目录.txt", text)
    peer.tap(send)
    expect(area(peer)).to_contain_text("请等对方保存并移除上一份副本", timeout=12000)
    expect(ui.btn("接收并校验")).to_have_count(0)
    result["image"] = verify(ui, "灰阶图.png", image)
    ui.tap(send)
    peer.tap("接收并校验")
    result["tiny"] = verify(peer, "标记.txt", tiny)
    expect(area(ui)).to_contain_text("对方已确认收到", timeout=12000)
    ui.tap("移除副本")
    peer.tap(send)
    ui.tap("接收并校验")
    result["text"] = verify(ui, "目录.txt", text)
    expect(area(peer)).to_contain_text("对方已确认收到", timeout=12000)
    result.update(preservedUnsaved=True, retriedWithoutReselect=True)
