"""Exercise the V9 book and idea list through a trusted local trial ZIP in Chromium."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import serve


def button(page, label):
    return page.get_by_role("button", name=label, exact=True)


def connect(browser, url, key, width, blocked):
    page = browser.new_page(viewport={"width": width, "height": {320: 640, 390: 844, 1280: 800}[width]},
                            has_touch=True, is_mobile=width < 800, timezone_id="Asia/Shanghai")
    page.set_default_timeout(6000)

    def local(route):
        u = urlsplit(route.request.url)
        if (u.scheme, u.netloc) == ("http", urlsplit(url).netloc) and key not in route.request.url:
            return route.continue_()
        blocked.append("network")
        route.abort()

    page.route("**/*", local)
    page.on("pageerror", lambda _: blocked.append("pageerror"))
    page.goto(url)
    button(page, "菜单与对话").click()
    page.get_by_placeholder("输入连接密钥").fill(key)
    button(page, "连接").click()
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    return page


def check_book(page, width, writes, capture, require_navigation):
    home = page.get_by_role("heading", name="全局", exact=True)
    book = page.get_by_role("region", name="对话空间")
    text = book.get_by_role("textbox")
    cdp = page.context.new_cdp_session(page)
    draft = "先想一想🙂\n还没写完"

    def tap(label):
        button(page, label).tap()

    def selected():
        return book.get_by_role("button", pressed=True).inner_text()

    def open_chat():
        expect(home).to_be_visible()
        tap("菜单与对话")
        tap("打开对话 · 创作 · 脉络")
        # The pager scrolls to the middle tab on entry. Wait for snap to finish.
        page.wait_for_timeout(450)
        expect(text).to_be_in_viewport(ratio=0.95)
        expect(book.get_by_role("button", pressed=True)).to_have_text("对话")

    def restored():
        expect(text).to_have_value(draft)
        expect(text).to_be_in_viewport(ratio=0.95)
        expect(book.get_by_role("button", pressed=True)).to_have_text("对话")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    tap("打开快捷轮盘")
    tap("全局")
    open_chat()
    text.tap()
    cdp.send("Input.imeSetComposition", {"text": "先想一想", "selectionStart": 4, "selectionEnd": 4})
    cdp.send("Input.insertText", {"text": "先想一想"})
    page.keyboard.insert_text("🙂")
    page.keyboard.press("Shift+Enter")
    page.keyboard.insert_text("还没写完")
    restored()
    tap("返回上一页")
    open_chat()
    restored()
    text.focus()
    page.keyboard.press("Escape")
    open_chat()
    restored()
    box = book.bounding_box()
    result = dict(viewport=width, panel=[round(box["x"]), round(box["x"] + box["width"])])
    capture(page, f"draft-{width}")

    def swipe(x, end):
        y = page.viewport_size["height"] // 2
        inside = book.evaluate("(e,[x,y])=>e.contains(document.elementFromPoint(x,y))", [x, y])
        for i in range(13):
            pos = dict(x=int(x + (end-x)*i/12), y=y)
            cdp.send("Input.dispatchTouchEvent",
                     dict(type="touchStart" if not i else "touchMove", touchPoints=[pos]))
            page.wait_for_timeout(25)
        cdp.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[]))
        page.wait_for_timeout(650)
        if page.url == "about:blank":
            return dict(start=x, hit=inside, navigation="about:blank")
        return dict(start=x, hit=inside, tab=selected(), textInView=text.evaluate(
            "e=>{const r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"))

    # Narrower gesture, entirely within the actual visible panel, also at desktop widths.
    a, b = [int(box["x"] + box["width"] * f) for f in (.83, .17)]
    result["panelSwipes"] = [swipe(a, b), swipe(b, a)]
    assert [(s["hit"], s["tab"], s["textInView"]) for s in result["panelSwipes"]] == [
        (True, "脉络", False), (True, "对话", True)], result
    restored()
    button(page, "创作").press("Enter")
    expect(book.get_by_role("button", pressed=True)).to_have_text("创作")
    expect(text).not_to_be_in_viewport()
    button(page, "对话").press("Space")
    page.wait_for_timeout(450)
    restored()
    page.keyboard.press("Escape")
    expect(home).to_be_visible()
    assert not writes
    open_chat()
    restored()
    transfer = button(book, "带到工作台")
    revised = transfer.is_visible()
    if require_navigation:
        expect(transfer).to_be_visible()
    warnings = []

    def cancel_leave(dialog):
        warnings.append(dialog.type)
        dialog.dismiss()

    if revised:
        page.on("dialog", cancel_leave)
        expect(button(book, "添加附件")).to_have_count(0)
        notice = "发送只保存在本机，机器人不会回复。"
        expect(book.get_by_text(notice, exact=True)).to_be_in_viewport()
        expect(button(book, "发送")).to_have_accessible_description(notice)
        expect(text).to_have_accessible_description(notice)
        # A real, user-activated history traversal, never a dispatched DOM event.
        text.tap()
        with page.expect_event("dialog"):
            page.evaluate("history.back()")
        assert warnings == ["beforeunload"]
        restored()
        result["cancelChatBack"] = True
    choices = []
    page.on("filechooser", lambda _: choices.append(True))
    if not revised:
        before = book.aria_snapshot()
        tap("添加附件")
        page.wait_for_timeout(300)
        assert not writes
        result["attachment"] = dict(fileChooser=bool(choices), bookChanged=before != book.aria_snapshot(),
                                    dialog=bool(page.get_by_role("dialog").count()))
    restored()
    tap("发送")
    expect(text).to_have_value("")
    expect(book.get_by_text(draft, exact=False)).to_have_count(1)
    text.fill("按回车的第二条")
    text.press("Enter")
    expect(text).to_have_value("")
    expect(book.get_by_text("按回车的第二条")).to_have_count(1)
    result["bubbles"] = dict(arrow=True, enter=True)
    capture(page, f"messages-{width}")
    if revised:
        page.reload()
        expect(button(page, "菜单与对话")).to_be_visible()
        assert warnings == ["beforeunload"]
        result["sentReloadWarnings"] = 0
        tap("打开快捷轮盘")
        tap("全局")
        open_chat()
        expect(book.get_by_text("按回车的第二条")).to_be_visible()
    text.fill(draft)
    a, b = int(width*.85), int(width*.15)
    result["screen"] = [swipe(a, b), swipe(b, a)]
    if result["screen"][0]["hit"]:
        assert result["screen"][0]["tab"] == "脉络"
        restored()
    elif page.url == "about:blank":
        assert not revised, "浏览器已离开仍有未发草稿的页面"
        page.go_forward()
        expect(button(page, "菜单与对话")).to_be_visible()
        result["forward"] = dict(book=book.is_visible())
        if not book.is_visible():
            tap("菜单与对话")
            tap("打开对话 · 创作 · 脉络")
        expect(text).to_be_in_viewport(ratio=.95)
        result["forward"].update(draft=text.input_value() == draft,
                                 posted=book.get_by_text("按回车的第二条").is_visible())
        capture(page, "after-forward")
    else:
        restored()
    if revised:
        result["swipeWarnings"] = len(warnings) - 1
        assert all(t == "beforeunload" for t in warnings)
        # Stage a draft without submitting. Keep the source, including line breaks.
        expect(transfer).to_be_in_viewport(ratio=0.95)
        tap("带到工作台")
        editor = page.get_by_role("textbox", name="你想办成什么？")
        expect(editor).to_have_value(draft)
        capture(page, f"transfer-{width}")
        tap("取消")
        open_chat()
        restored()
        # Keep an independent idea while changing the chat. No silent overwrite.
        text.fill("另一条草稿")
        tap("带到工作台")
        expect(page.get_by_text("工作台已有草稿，请先到「记一件事」处理。")).to_be_visible()
        expect(text).to_have_value("另一条草稿")
        text.clear()
        tap("返回上一页")
        tap("记一件事")
        expect(editor).to_have_value(draft)
        editor.tap()
        n = len(warnings)
        with page.expect_event("dialog"):
            page.evaluate("location.reload()")
        assert warnings[n:] == ["beforeunload"]
        expect(editor).to_have_value(draft)
        tap("清空")
        expect(editor).to_have_value("")
        page.reload()
        expect(button(page, "菜单与对话")).to_be_visible()
        assert warnings[n:] == ["beforeunload"] and not choices
        result.update(transfer=True, independentDraft=True, cancelIdeaReload=True, clearedReloadWarnings=0)
    assert not writes
    result["writes"] = len(writes)
    cdp.detach()
    return result


def check_search(page, other, writes, capture):
    titles = ["山里出游", "山里摄影", "市内读书", "市内运动"]
    for i, title in enumerate(titles):
        button(page, "记一件事").click()
        page.get_by_role("textbox").fill(title)
        button(page, "仅讨论").click()
        if i in (1, 2):
            button(page, "暂时放下").click()
        button(page, "返回").click()
        expect(button(page, title)).to_be_visible()
    assert writes == ["POST"] * 6
    main = page.get_by_role("main")
    search = main.get_by_role("searchbox")
    headings = main.get_by_role("heading", level=2)

    def check(query, active, paused):
        search.fill(query)
        labels = [label + f"（{n}）" for label, n in [("还在考虑", len(active)), ("暂时放下", len(paused))] if n]
        expect(headings).to_have_text(labels)
        for i, title in enumerate(titles):
            expect(button(main, title)).to_have_count(int(i in active + paused))
        expect(search).to_have_value(query)

    # Read both headings and buttons in one DOM snapshot, including changes
    # between frames. Don't infer coexistence from separate locator calls.
    main.evaluate("""m => {
      window.framesSeen = [];
      const record = () => {
        const state = {
          filter:m.querySelector('input[type=search]')?.value ?? null,
          headings:[...m.querySelectorAll('h2')].map(e=>e.textContent),
          rows:[...m.querySelectorAll('button[aria-haspopup=dialog]')].map(e=>e.textContent)
        };
        if (JSON.stringify(window.framesSeen.at(-1)) !== JSON.stringify(state)) window.framesSeen.push(state);
      };
      new MutationObserver(record).observe(m,{subtree:true, childList:true, characterData:true});
      record();
    }""")
    check("", [0, 3], [1, 2])
    check("山里", [0], [1])
    check("摄影", [], [1])
    check("没有这条", [], [])
    expect(main.get_by_text("没有匹配的想法", exact=False)).to_be_visible()
    button(main, "清除搜索").click()
    expect(search).to_be_focused()
    check("", [0, 3], [1, 2])
    check("摄影", [], [1])
    page.wait_for_timeout(2100)
    # A second real client changes another item. Hold only the ensuing list GET.
    button(other, "打开快捷轮盘").click()
    button(other, "裁决").click()
    button(other, titles[0]).dblclick()
    search.press("End")
    expect(search).to_be_focused()
    capture(page, "before-refresh")
    delayed = []
    endpoint = "**/api/stage-e/deliberations"
    page.route(endpoint, lambda route: delayed.append(route) if route.request.method == "GET" else route.fallback())
    try:
        with page.expect_request(lambda req: req.url.endswith("/deliberations") and req.method == "GET"):
            button(other, "暂时放下").click()
        page.wait_for_timeout(500)
        assert delayed
        during = dict(headings=headings.all_inner_texts(), rows=button(main, titles[1]).count(),
                      search=search.count(), focused=search.count() == 1 and search.evaluate("e=>e===document.activeElement"))
        capture(page, "during-refresh")
    finally:
        page.unroute(endpoint)
        for route in delayed:
            route.fallback()
    expect(search).to_have_value("摄影")
    expect(headings).to_have_text(["暂时放下（1）"])
    expect(button(main, titles[1])).to_be_visible()
    after = dict(focused=search.evaluate("e=>e===document.activeElement"))
    page.keyboard.insert_text("课")
    after["continued"] = search.input_value()
    capture(page, "after-refresh")
    check("", [3], [0, 1, 2])
    check("山里", [], [0, 1])
    check("", [3], [0, 1, 2])
    states = page.evaluate("window.framesSeen")
    assert all(bool(s["headings"]) == bool(s["rows"]) for s in states), states
    assert writes == ["POST"] * 6
    return dict(during=during, after=after, states=states, searchWrites=len(writes)-6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--images", type=Path, help="optional new directory for screenshots")
    parser.add_argument("--require-focus", action="store_true", help="fail on interrupted search input during refresh")
    parser.add_argument("--require-navigation", action="store_true", help="require transfer and unsaved text protection")
    args = parser.parse_args()
    if args.images:
        args.images.mkdir()

    def capture(page, name):
        if args.images:
            page.screenshot(path=args.images/f"{name}.png", animations="disabled")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            print(json.dumps(dict(chromium=browser.version, kit=sha256(args.kit.read_bytes()).hexdigest())))
            for width in (320, 1280, 390):
                with TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    with ZipFile(args.kit) as z:
                        z.extractall(root)
                    with serve(root, sys.executable) as (url, key):
                        blocked, writes = [], []
                        page = connect(browser, url, key, width, blocked)
                        page.on("request", lambda r: writes.append(r.method) if r.method != "GET" else None)
                        if width == 320:
                            other = connect(browser, url, key, width, blocked)
                            search = check_search(page, other, writes, capture)
                            print(json.dumps(search, ensure_ascii=False), flush=True)
                            if args.require_focus:
                                assert not search["during"]["headings"] and not search["during"]["rows"]
                                assert search["during"]["focused"] and search["after"] == {
                                    "focused": True, "continued": "摄影课"}, "刷新期间搜索输入中断"
                            other.close()
                            writes.clear()
                        print(json.dumps(check_book(page, width, writes, capture, args.require_navigation), ensure_ascii=False), flush=True)
                        page.close()
                        assert not blocked
        finally:
            browser.close()


if __name__ == "__main__":
    main()
