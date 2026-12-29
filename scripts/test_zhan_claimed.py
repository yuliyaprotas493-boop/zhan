"""Open two existing file orders from the wish composer in a trusted local trial ZIP."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import connect, serve


TITLES = {"生成项目文件校验清单": "inventory", "查找内容相同的文件": "duplicates"}


def button(page, text):
    return page.get_by_role("button", name=text, exact=True)


def enter(page, text):
    button(page, "记一件事").click()
    page.locator(".wish-form textarea").fill(text)


def seed(browser, url, key):
    """Fresh temporary sample files only. Submit each distinct order once."""
    page, blocked = connect(browser, url, key)
    goals = {}
    for title in TITLES:
        enter(page, title)
        with page.expect_response(lambda r: r.url.endswith("/goals") and r.request.method == "POST") as sent:
            button(page, "开始办理").click()
        data = sent.value.json()
        assert sent.value.ok and data["status"] == "awaiting_review"
        goals[title] = data["id"]
        expect(page.locator(".wish-form")).to_be_hidden()
        expect(page.get_by_text(title,exact=True).first).to_be_visible()
    assert not blocked and len(set(goals.values())) == 2
    page.close()
    return goals


def check(browser, url, key, width, goals):
    page, blocked = connect(browser, url, key, width)
    attempted = []
    errors = []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))

    def reads_only(route):
        if route.request.method not in ("GET", "HEAD", "OPTIONS"):
            attempted.append(route.request.method)
            return route.abort()
        return route.fallback()

    page.route("**/*", reads_only)
    sheet = page.get_by_role("dialog", name="详情")
    for title, gid in goals.items():
        enter(page, title)
        action = button(page, "查看任务")
        expect(action).to_be_enabled()
        path = "/api/stage-e/workspaces/" + gid
        with page.expect_response(lambda r: urlsplit(r.url).path == path and r.request.method == "GET") as read:
            if width < 800:
                action.tap()
            else:
                action.press("Enter")
        data = read.value.json()
        assert read.value.ok and data["id"] == gid and data["text"] == title
        assert data["projectDelivery"]["work"]["kind"] == TITLES[title]
        expect(sheet.get_by_text("任务详情",exact=True)).to_be_visible()
        expect(sheet.get_by_role("heading",name=title,exact=True)).to_be_visible()
        expect(sheet.locator(".order-records")).to_be_visible()
        assert sheet.locator(".sheet-body").evaluate("n => n.scrollWidth <= n.clientWidth + 1")
        page.keyboard.press("Escape")
        expect(sheet).to_be_hidden()
        expect(page.get_by_role("heading",name="任务",exact=True)).to_be_visible()
    assert not errors and not blocked and not attempted, (errors,blocked,attempted)
    page.close()


def run(kit, python, chromium):
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        with ZipFile(kit) as archive:
            archive.extractall(root)
        print("本地包 SHA-256", sha256(kit.read_bytes()).hexdigest())
        browser = pw.chromium.launch(executable_path=chromium, args=["--disable-background-networking"])
        try:
            with serve(root, python) as (url, key):
                goals = seed(browser,url,key)
                for width in (320,390,1280):
                    check(browser,url,key,width,goals)
                    print(f"Chromium {browser.version} 宽 {width}，两份原单逐一核对，返回任务页，零写请求。")
            work = root / "demo/work"
            records = [json.loads(p.read_bytes()) for p in work.glob("goals/*/meta.json")]
            assert len(records) == 2 and {r["goalId"] for r in records} == set(goals.values())
            assert all(r["status"] == "awaiting_review" and not r["modelCalls"] for r in records)
            assert not list(work.glob("goals/*/acceptance.json"))
            print("仅两份不同的本地演练单，各创建一次，停在待审。")
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--python", default="/usr/bin/python3")
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    args = parser.parse_args()
    run(args.zip,args.python,args.chromium)
