"""Use all three changes in one 1280-wide touch session, confined to the panel."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent / "manual-2cd3940"))
import device

device.width, device.height = 1280, 800
with device.session(sys.argv[1]) as page:
    print(page.context.browser.version, page.viewport_size)
    writes = []
    page.on("request", lambda r: writes.append(r.method) if r.method != "GET" else None)

    def tap(label):
        page.get_by_role("button", name=label, exact=True).tap()

    draft = "还在想🙂\n先放一放"
    for i, title in enumerate(("读书", "画画")):
        tap("记一件事")
        page.get_by_role("textbox").fill(title)
        tap("仅讨论")
        if i:
            tap("暂时放下")
        tap("返回")
    groups = page.get_by_role("heading", level=2)
    labels = ["还在考虑（1）", "暂时放下（1）"]
    device.expect(groups).to_have_text(labels)
    assert writes == ["POST"] * 3
    tap("菜单与对话")
    tap("暖纸")
    themes = ["浅色", "深色", "暖纸"]
    for t in themes:
        device.expect(page.get_by_role("button", name=t, exact=True)).to_have_attribute(
            "aria-pressed", str(t == "暖纸").lower())
    tap("打开对话 · 创作 · 脉络")
    book = page.get_by_role("region", name="对话空间")
    text = book.get_by_role("textbox")
    page.wait_for_timeout(550)
    text.fill(draft)
    cdp = page.context.new_cdp_session(page)
    for a, b, name in ((781, 498, "脉络"), (498, 781, "对话")):
        assert book.evaluate("(e,x)=>e.contains(document.elementFromPoint(x,400))", a)
        for i in range(13):
            cdp.send("Input.dispatchTouchEvent", dict(type="touchMove" if i else "touchStart",
                     touchPoints=[dict(x=int(a + (b-a)*i/12), y=400)]))
            page.wait_for_timeout(25)
        cdp.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[]))
        page.wait_for_timeout(650)
        device.expect(book.get_by_role("button", name=name, exact=True)).to_have_class("seg-btn is-active")
        print(a, b, name)
    device.expect(text).to_have_value(draft)
    page.screenshot(path="conversation.png")
    tap("返回上一页")
    device.expect(groups).to_have_text(labels)
    page.screenshot(path="ideas.png")
    tap("菜单与对话")
    device.expect(page.get_by_role("button", name="暖纸", exact=True)).to_have_attribute("aria-pressed", "true")
    tap("打开对话 · 创作 · 脉络")
    device.expect(text).to_have_value(draft)
    page.keyboard.press("Escape")
    device.expect(groups).to_have_text(labels)
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert writes == ["POST"] * 3
    print("暖纸仍选中，触控和键盘均回到原列表，分组 1/1，草稿一致，除建两条想法和暂停一次外没有新增写请求。")
