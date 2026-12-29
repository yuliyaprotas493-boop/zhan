"""Real offline Chromium + a fresh local kit. No model or task dispatch."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import connect, serve
from zhan_local_kit import build


def exercise(page, width):
    writes = []
    page.on("request", lambda r: writes.append(urlsplit(r.url).path)
            if r.method not in {"GET", "HEAD", "OPTIONS"} else None)

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def activate(control):
        if width < 800:
            control.tap()
        else:
            control.click()

    def history():
        return page.evaluate("localStorage.getItem('muse_workbench_v9_chat')")

    chat = page.get_by_label("对话草稿", exact=True)
    transfer = button("带到工作台")
    wish = page.locator(".wish-form textarea")
    bubbles = page.locator(".chat-bubble")

    def open_book():
        button("菜单与对话").click()
        button("打开对话 · 创作 · 脉络").click()
        expect(chat).to_be_in_viewport(ratio=0.95)
        expect(transfer).to_be_in_viewport(ratio=1)
        expect(button("发送")).to_be_in_viewport(ratio=1)
        expect(page.get_by_text("发送只保存在本机，机器人不会回复。")).to_be_visible()
        for control in (button("返回上一页"), chat, transfer, button("发送")):
            box = control.bounding_box()
            assert 0 <= box["x"] and box["x"] + box["width"] <= width + 1, box
        assert chat.bounding_box()["width"] >= 72

    open_book()
    chat.fill("   ")
    activate(transfer)
    expect(page.get_by_text("先写下想带到工作台的内容。")).to_be_visible()
    page.get_by_text("先写下想带到工作台的内容。").click(trial=True)
    expect(chat).to_have_value("   ")
    chat.fill("单独记在本机")
    button("发送").click()
    expect(bubbles).to_have_count(1)
    expect(chat).to_have_value("")
    button("新对话").click()
    expect(bubbles).to_have_count(0)
    button("历史").click()
    expect(bubbles).to_have_count(1)
    bubbles.click(button="right")
    page.locator(".dot-reaction-pill button").first.click()
    expect(page.locator(".chat-reaction-badge")).to_be_visible()
    bubbles.click(button="right")
    button("回复").click()
    chat.fill("保留引用")
    activate(transfer)
    expect(page.get_by_text("只能带文字，请先移除引用或取消回复。")).to_be_visible()
    expect(chat).to_have_value("保留引用")
    button("取消回复").click()
    activate(button("返回上一页"))
    expect(button("记一件事")).to_be_visible()
    button("记一件事").click()
    expect(wish).to_have_value("")
    wish.fill("原来的愿望草稿")
    button("取消").click()
    open_book()
    expect(chat).to_have_value("保留引用")
    activate(transfer)
    expect(page.get_by_text("工作台已有草稿，请先到「记一件事」处理。")).to_be_visible()
    expect(chat).to_have_value("保留引用")
    page.locator(".book-topbar").dblclick(position={"x": 5, "y": 5})
    button("记一件事").click()
    expect(wish).to_have_value("原来的愿望草稿")
    button("清空").click()
    button("取消").click()

    open_book()
    chat.clear()
    chat.focus()
    ime = page.context.new_cdp_session(page)
    ime.send("Input.imeSetComposition", {"text":"周末", "selectionStart":2, "selectionEnd":2})
    ime.send("Input.insertText", {"text":"周末"})
    ime.detach()
    expect(chat).to_have_value("周末")
    page.keyboard.press("Shift+Enter")
    page.keyboard.insert_text("安排读书会  ")
    draft = "周末\n安排读书会  "
    expect(chat).to_have_value(draft)
    before = history()
    activate(transfer)
    expect(wish).to_have_value(draft)
    expect(button("交给绽")).to_be_enabled()
    button("取消").click()
    open_book()
    expect(chat).to_have_value(draft)
    expect(bubbles).to_have_count(1)
    transfer.press("Enter")
    expect(wish).to_have_value(draft)
    assert history() == before and not writes, writes
    endpoint = "/api/stage-e/deliberations"
    with page.expect_response(lambda r: urlsplit(r.url).path == endpoint and r.request.method == "POST") as saved:
        activate(button("仅讨论"))
    response = saved.value
    assert response.request.post_data_json["text"] == draft
    note = response.json()
    assert response.ok and note["actionAllowed"] is False and note["text"] == draft
    expect(button("添加做法")).to_be_visible()
    page.keyboard.press("Escape")
    open_book()
    expect(chat).to_have_value(draft)
    expect(bubbles).to_have_count(1)
    assert writes == [endpoint] and history() == before, writes


def run(root, python, chromium):
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        archive = Path(tmp) / "kit.zip"
        build(root, archive)
        browser = pw.chromium.launch(executable_path=chromium, args=["--disable-background-networking"])
        try:
            for width in (320, 390, 1280):
                folder = Path(tmp) / str(width)
                with ZipFile(archive) as z:
                    z.extractall(folder)
                with serve(folder, python) as (url, token):
                    page, blocked = connect(browser, url, token, width)
                    exercise(page, width)
                    assert not blocked
                    page.close()
                print(f"Chromium {browser.version}，宽 {width}，本机记录、冲突和转接通过，仅按选择保存一次讨论。")
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", default="/usr/bin/python3")
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    args = parser.parse_args()
    run(args.root, args.python, args.chromium)
