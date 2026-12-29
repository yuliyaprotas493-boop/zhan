"""Independent V9 menu check. Pass a clean extracted zhan-local kit, never a user workspace."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_zhan_local_kit import connect, serve

IDEA = "周末带孩子沿着河边找回上次的木棉树，先比较两条路线。"
OTHER = "周末把旧书分给邻居，先列一份书目。"
BEFORE, AFTER = "从石桥出发", "从小码头出发"
NEEDLE = "木棉"


def click(page, label):
    page.get_by_role("button", name=label, exact=True).first.click()


def option(page, text):
    click(page, "添加做法")
    page.get_by_placeholder("写一个值得比较的做法").fill(text)
    click(page, "加入比较")
    expect(page.get_by_text(text, exact=True).first).to_be_visible()


def seed(page):
    click(page, "说说我的想法")
    page.locator("textarea:visible").fill(IDEA)
    click(page, "仅讨论")
    option(page, BEFORE)
    click(page, "返回")
    page.get_by_text("记一件事…", exact=True).first.click()
    page.locator("textarea:visible").fill(OTHER)
    click(page, "仅讨论")
    expect(page.get_by_text(OTHER, exact=True).first).to_be_visible()
    print("Created two distinct ideas using 仅讨论. Prior option:", BEFORE)


def menu(page):
    page.get_by_label("菜单与对话").click()
    drawer = page.get_by_label("工具抽屉")
    expect(drawer).to_be_visible()
    field = drawer.get_by_role("searchbox")
    if field.is_visible() and field.is_enabled():
        field.fill(NEEDLE)
    page.wait_for_timeout(400)
    return drawer


def disconnected(browser, url, width):
    anon = browser.new_page(viewport={"width": width, "height": 844})
    blocked = []
    def local(route):
        if urlsplit(route.request.url).netloc != urlsplit(url).netloc:
            blocked.append(True)
            return route.abort()
        return route.continue_()
    anon.route("**/*", local)
    anon.goto(url)
    drawer = menu(anon)
    assert all(word not in drawer.inner_text() for word in (NEEDLE, "旧书", BEFORE))
    assert not blocked
    print("Unconnected menu: no private matches")
    anon.close()


def check(browser, url, key, width):
    page, blocked = connect(browser, url, key, width)
    seed(page)
    assert not blocked
    page.close()
    disconnected(browser, url, width)
    page, blocked = connect(browser, url, key, width)
    expect(page.get_by_text(IDEA, exact=True).first).to_be_visible()
    print("Task page after reconnect:", IDEA)
    drawer = menu(page)
    match = drawer.get_by_text(NEEDLE, exact=False).first
    try:
        match.wait_for(state="visible",timeout=2500)
    finally:
        assert key not in drawer.inner_text()
        print("Menu search", NEEDLE, "=>", " / ".join(drawer.inner_text().splitlines()))
        assert not blocked
    assert "旧书" not in drawer.inner_text()
    match.click()
    expect(page.get_by_text(BEFORE, exact=True).first).to_be_visible()
    option(page, AFTER)
    expect(page.get_by_text(BEFORE, exact=True).first).to_be_visible()
    assert not blocked
    print("Original discussion resumed:", BEFORE, AFTER)
    page.close()


def run(kit, width):
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root = Path(tmp).resolve()
        os.environ["TMPDIR"] = str(root)
        shutil.copytree(kit, root / "zhan-local")
        manifest = (root / "zhan-local/manifest.json").read_bytes()
        print("Revision", json.loads(manifest)["revision"], "manifest SHA256", sha256(manifest).hexdigest())
        with sync_playwright() as pw, serve(root, sys.executable) as (url, key):
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
            print("Chromium", browser.version, "viewport", width, 844)
            try:
                check(browser, url, key, width)
            finally:
                browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not use -O")
    run(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1366)
