"""Offline Chromium regression for canceling a material draft in a clean Linux kit."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import connect, serve
from zhan_local_kit import build


def exercise(page, saved_position):
    posts, prompts = [], []
    page.on("request", lambda r: posts.append(urlsplit(r.url).path) if r.method == "POST" else None)

    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    def cancel(*, discard=None, keyboard=False):
        count = len(prompts)

        def answer(dialog):
            prompts.append((dialog.type, dialog.message))
            dialog.accept() if discard else dialog.dismiss()

        page.on("dialog", answer)
        try:
            if keyboard:
                button("取消").press("Enter")
            else:
                button("取消").click()
        finally:
            page.remove_listener("dialog", answer)
        if discard is None:
            assert len(prompts) == count
        else:
            assert len(prompts) == count + 1
            assert prompts[-1][0] == "confirm" and "放弃" in prompts[-1][1]

    button("说说我的想法").click()
    page.locator(".input-sheet textarea").fill("安排社区读书会")
    button("仅讨论").click()
    option = page.get_by_label("写一个值得比较的做法")
    button("添加做法").click()
    # Empty editors still close with no prompt. The wider draft guard now
    # protects a filled option in exactly the same way as filled evidence.
    cancel()
    expect(option).to_be_hidden()
    button("添加做法").click()
    opening = posts.copy()
    option.fill("尚未确定的做法")
    cancel(discard=False)
    expect(option).to_have_value("尚未确定的做法")
    cancel(discard=True)
    expect(option).to_be_hidden()
    assert posts == opening
    for name in ("周末上午", "工作日晚上"):
        button("添加做法").click()
        option.fill(name)
        button("加入比较").click()
        expect(option).to_be_hidden()

    card = page.locator(".wish-candidate").filter(has_text="工作日晚上")
    add = card.get_by_role("button", name="补材料")
    src = page.get_by_label("材料出处")
    body = page.get_by_label("这份材料具体说明了什么？")
    choice = page.get_by_label("对应做法")
    position = page.get_by_label("这份材料的作用")
    before = posts.copy()
    add.click()
    expect(choice).to_have_value("工作日晚上")
    cancel()
    expect(src).to_be_hidden()
    add.click()
    choice.select_option(label="周末上午")
    cancel(discard=False)
    expect(choice).to_have_value("周末上午")
    choice.select_option(label="工作日晚上")
    position.select_option("challenge")
    cancel(discard=False)
    expect(position).to_have_value("challenge")
    position.select_option("support")
    src.fill("活动记录")
    cancel(discard=False)
    expect(src).to_have_value("活动记录")
    src.clear()
    cancel()  # All fields have returned to their initial values.
    expect(src).to_be_hidden()

    add.click()
    body.focus()
    ime = page.context.new_cdp_session(page)
    ime.send("Input.imeSetComposition", {"text": "周三", "selectionStart": 2, "selectionEnd": 2})
    ime.send("Input.insertText", {"text": "周三"})
    ime.detach()
    cancel(discard=False, keyboard=True)
    expect(body).to_have_value("周三")
    draft = "周三场地空闲。\n可容纳十个人。"
    body.fill(draft)
    src.fill("管理员留言")
    cancel(discard=False)
    expect(body).to_have_value(draft)
    expect(src).to_have_value("管理员留言")
    body.fill(draft + "需要提前预约。")
    cancel(discard=True)
    expect(body).to_be_hidden()
    expect(card.get_by_text("支持的出处 0 个，质疑的出处 0 个。", exact=True)).to_be_visible()
    add.click()
    expect(body).to_have_value("")
    expect(src).to_have_value("")
    expect(position).to_have_value("support")
    expect(choice).to_have_value("工作日晚上")
    src.fill("周二通知")
    saved_text = "晚间正常开放" if saved_position == "support" else "晚间提前闭馆"
    body.fill(saved_text)
    position.select_option(saved_position)
    cancel(discard=False)
    expect(position).to_have_value(saved_position)
    assert posts == before, "取消或继续编辑时不应提交"
    with page.expect_response(lambda r: "/deliberations/" in r.url and r.request.method == "POST") as saved:
        button("保存材料").click()
    data = saved.value.json()
    assert data["actionAllowed"] is False
    evidence, = data["evidence"]
    assert (evidence["option"], evidence["position"], evidence["source"], evidence["text"]) == (
        "工作日晚上", saved_position, "周二通知", saved_text)
    counts = "支持的出处 1 个，质疑的出处 0 个。" if saved_position == "support" else "支持的出处 0 个，质疑的出处 1 个。"
    expect(card.get_by_text(counts, exact=True)).to_be_visible()
    assert len(posts) == len(before) + 1 and "/api/stage-e/goals" not in posts


def run(root, python, chromium):
    with TemporaryDirectory() as tmp:
        archive = Path(tmp) / "kit.zip"
        print("临时包", build(root, archive))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=chromium, args=["--disable-background-networking"])
            try:
                for width in (320, 390, 1280):
                    folder = Path(tmp) / str(width)
                    with ZipFile(archive) as z:
                        z.extractall(folder)
                    with serve(folder, python) as (url, token):
                        page, blocked = connect(browser, url, token, width)
                        exercise(page, "support" if width == 390 else "challenge")
                        assert not blocked
                        page.close()
                    print(f"Chromium {browser.version}，宽 {width}，取消、保留、丢弃和单次保存通过。")
            finally:
                browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", default="/usr/bin/python3")
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    args = parser.parse_args()
    run(args.root, args.python, args.chromium)
