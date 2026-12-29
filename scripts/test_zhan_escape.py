"""Exercise the menu with a real keyboard in Chromium against a trusted trial ZIP."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import connect, serve


def exercise(page):
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    press = page.keyboard.press
    menu = button("菜单与对话")
    drawer = page.get_by_role("complementary", name="工具抽屉")
    search = drawer.get_by_role("searchbox", name="搜索工作台")
    heading = page.get_by_role("heading", name="任务", exact=True)

    def escape():
        press("Escape")
        expect(drawer).to_be_hidden()
        expect(menu).to_be_focused()

    expect(heading).to_be_visible()
    for _ in range(16):
        if menu.and_(page.locator(":focus")).count():
            break
        press("Tab")
    expect(menu).to_be_focused()
    for _ in range(2):
        press("Enter")
        expect(drawer).to_be_visible()
        escape()
        expect(heading).to_be_visible()
    print("Esc returns focus to the menu; Enter reopens it.")

    press("Enter")
    expect(search).to_be_visible()
    search.fill("没有这条记录")
    expect(drawer.get_by_text("无匹配项")).to_be_visible()
    escape()
    press("Enter")
    expect(search).to_have_value("")
    button("成员名册").click()
    expect(button("刷新名册")).to_be_visible()
    escape()
    press("Enter")
    expect(search).to_be_visible()
    button("打开对话 · 创作 · 脉络").click()
    book = page.get_by_label("对话空间")
    expect(book).to_be_visible()
    press("Escape")
    expect(book).to_be_hidden()
    expect(menu).to_be_visible()
    expect(menu).not_to_be_focused()

    editor = page.locator(".wish-form textarea")
    button("记一件事").click()
    editor.fill("保留在这里，不提交")
    press("Escape")
    expect(editor).to_be_hidden()
    expect(menu).not_to_be_focused()
    button("记一件事").click()
    expect(editor).to_have_value("保留在这里，不提交")
    press("Escape")

    page.set_viewport_size({"width": 390, "height": 435})
    area = page.locator("main.view-scroll")
    area.hover()
    page.mouse.wheel(0, 900)
    page.wait_for_function("() => document.querySelector('main.view-scroll').scrollTop > 0")
    position = area.evaluate("el => el.scrollTop")
    menu.click()
    expect(drawer).to_be_visible()
    escape()
    assert area.evaluate("el => el.scrollTop") == position
    print("Search, book exit, draft and scroll preserved.")

    button("打开快捷轮盘").click()
    button("成果").click()
    expect(page.get_by_role("heading", name="成果", exact=True)).to_be_visible()
    menu.click()
    expect(drawer).to_be_visible()
    escape()
    expect(page.get_by_role("heading", name="成果", exact=True)).to_be_visible()
    press("Enter")
    button("断开连接").click()
    expect(drawer).to_be_hidden()
    expect(menu).to_be_visible()
    expect(menu).not_to_be_focused()
    menu.click()
    expect(drawer.get_by_placeholder("输入连接密钥")).to_be_visible()
    escape()
    button("打开快捷轮盘").click()
    button("裁决").click()
    # The disconnected screen can also open the same drawer, without the dock.
    button("连接本机工作台").click()
    expect(drawer).to_be_visible()
    press("Escape")
    expect(drawer).to_be_hidden()
    expect(menu).to_be_visible()
    expect(menu).not_to_be_focused()
    menu.click()
    button("标准视图").click()
    expect(menu).to_have_count(0)
    expect(page.locator(".mv9-app")).to_have_count(0)
    print("View change and sign-out did not restore the old menu.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        with ZipFile(args.kit) as z:
            z.extractall(root)
        with serve(root, sys.executable, default_home=True) as (url, key):
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
            try:
                page, blocked = connect(browser, url, key, width=1280)
                errors = []
                page.on("pageerror", lambda e: errors.append(type(e).__name__))
                exercise(page)
                assert not blocked and not errors
            finally:
                browser.close()
        work = root / "newuser/.local/share/zhan-trial/work"
        assert work.is_dir() and not list(work.glob("goals/*/meta.json"))


if __name__ == "__main__":
    main()
