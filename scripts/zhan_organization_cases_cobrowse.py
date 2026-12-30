"""Two real local windows. Only an explicitly opened static page may be shared."""
from playwright.sync_api import expect


def cobrowse(ui):
    ui.menu("浏览网页")
    page = ui.p
    viewer = page.get_by_role("region", name="受限浏览器")
    primary = viewer.locator(".wv-content").first
    source = ("<title>社区书房导览</title><h1>志愿者手册</h1><a href='#visit'>跳到参观说明</a>"
              "<p>两人核对当日工作安排。</p><form><input value='不带入表单'></form>"
              "<img src='https://example.invalid/photo'><script>throw Error('不执行')</script>"
              + "".join(f"<p>第 {i} 组开始整理书架。</p>" for i in range(1, 81))
              + "<h2 id='visit'>参观说明</h2><p>请先登记再入场。</p>" * 3)
    viewer.locator("input[type=file]").first.set_input_files(dict(
        name="导览.html", mimeType="text/html", buffer=source.encode()))
    expect(primary).to_contain_text("第 80 组")
    viewer.get_by_label("查找本页文字").fill("只留在主窗口的查找内容")

    def connect():
        with page.expect_popup() as opening:
            ui.tap("另开共读窗口", viewer)
        peer = opening.value
        peer.on("pageerror", lambda e: ui.row["errors"].append(type(e).__name__))
        content = peer.get_by_label("共读页面内容")
        expect(content).to_contain_text("第 80 组")
        assert peer.url == "about:blank" and peer.evaluate("window.opener === null")
        assert content.text_content() == primary.text_content()
        expect(peer.locator("input,form,img,script,iframe,a[href]")).to_have_count(0)
        expect(peer.locator("body")).not_to_contain_text("只留在主窗口的查找内容")
        expect(ui.btn("下翻", peer)).to_be_disabled()
        expect(ui.btn("跳到参观说明", peer)).to_be_disabled()
        expect(viewer).to_contain_text("两窗只看")
        return peer, content

    def position(pane):
        return pane.evaluate("el => el.scrollTop")

    def moved(window, condition):
        window.wait_for_function(f"() => document.querySelector('.wv-content').scrollTop {condition}")

    peer, copy = connect()
    copy.press("PageDown")
    moved(peer, "> 0")
    assert position(primary) == 0
    # Synthetic clicks cannot approve an operation.
    ui.btn("授权共读窗口 60 秒", viewer).evaluate("b => b.click()")
    expect(ui.btn("下翻", peer)).to_be_disabled()
    ui.tap("授权共读窗口 60 秒", viewer)
    expect(viewer).to_contain_text("共读窗口操作")
    expect(peer.locator(".wv-status")).to_contain_text("共读窗口操作")
    expect(ui.btn("跳到参观说明", viewer)).to_be_disabled()
    ui.tap("下翻", peer)
    moved(page, "> 0")
    assert position(copy) > 0
    ui.row["peerTurn"] = [position(primary), position(copy)]
    ui.tap("跳到参观说明", peer)
    for pane in (primary, copy):
        expect(pane.get_by_text("请先登记再入场。").first).to_be_in_viewport()
    ui.shot("following")
    assert peer.evaluate("document.documentElement.scrollWidth <= innerWidth")
    peer.screenshot(path=ui.dest / "reader.png")
    ui.row["shots"].append("reader")
    ui.tap("立即撤回", viewer)
    expect(ui.btn("下翻", peer)).to_be_disabled()
    expect(ui.btn("跳到参观说明", peer)).to_be_disabled()
    before = position(primary)
    copy.press("Home")
    moved(peer, "=== 0")
    assert position(primary) == before
    ui.tap("本人操作 60 秒", viewer)
    expect(peer.locator(".wv-status")).to_contain_text("主窗口操作")
    moved(peer, "> 0")
    copy_before = position(copy)
    ui.tap("上翻", viewer)
    moved(peer, f"< {copy_before}")
    assert position(primary) < before
    ui.row["ownerTurn"] = [position(primary), position(copy)]
    ui.tap("立即撤回", viewer)
    ui.tap("授权共读窗口 60 秒", viewer)
    ui.tap("交还操作权", peer)
    expect(viewer).to_contain_text("两窗只看")
    ui.tap("授权共读窗口 60 秒", viewer)
    with peer.expect_event("close"):
        ui.tap("新建浏览器标签", viewer)
    ui.tap("关闭第 2 个标签", viewer)
    expect(ui.btn("立即撤回", viewer)).to_have_count(0)
    peer, _ = connect()
    ui.tap("授权共读窗口 60 秒", viewer)
    peer.close()
    expect(ui.btn("另开共读窗口", viewer)).to_be_visible()
    expect(ui.btn("立即撤回", viewer)).to_have_count(0)
    peer, _ = connect()
    with peer.expect_event("close"):
        ui.tap("刷新", viewer)
    expect(primary).to_contain_text("第 80 组")
    assert not ui.row["blocked"]
    ui.row.update(sameProjection=True, isolated=True, anchor=True, withdrawn=True, externalRequests=0)
    ui.shot("independent")
