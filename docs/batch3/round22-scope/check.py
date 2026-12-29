"""Exercise an unpacked offline kit with isolated, unsigned sample data."""
import argparse
import json
import re
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


@contextmanager
def trial(kit, costs):
    with tempfile.TemporaryDirectory() as folder:
        data = Path(folder).resolve() / "data"
        cmd = [sys.executable, "-B", str(kit / "start.py"), "--data", str(data), "--port", "0"]
        if costs:
            cmd.append("--compare-costs")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            url = proc.stdout.readline().split()[0]
            assert urlsplit(url).hostname == "127.0.0.1"
            yield url, json.loads((data / "work/.owner").read_text())
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try:
                proc.communicate(timeout=45)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def connect(browser, url, key, label, posts):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page.set_default_timeout(15000)

    def route(req):
        target = req.request.url
        if urlsplit(target).netloc == urlsplit(url).netloc and key not in target:
            return req.continue_()
        return req.abort()

    def observe(response):
        path = urlsplit(response.url).path.split("/")[-1]
        if response.request.method == "POST" and path in ("goals", "intent-preview", "deliberations"):
            posts.append((label, path, response.status))

    page.route("**/*", route)
    page.goto(url)
    page.get_by_label("菜单与对话").click()
    page.get_by_placeholder("输入连接密钥").fill(key)
    button(page, "连接").click()
    expect(button(page, "记一件事")).to_be_visible(timeout=15000)
    page.on("response", observe)
    return page


def snapshot(page, label):
    page.wait_for_timeout(350)
    sheet = page.locator("form:visible").filter(has=page.get_by_role("textbox"))
    text = sheet.inner_text() if sheet.count() == 1 else page.locator("body").aria_snapshot()
    print(label, " | ".join(text.splitlines())[:380])
    return text


def run(browser, kit, costs, check):
    mode = "报价" if costs else "文件"
    posts = []
    with trial(kit, costs) as (url, key):
        a = connect(browser, url, key, "A", posts)
        b = connect(browser, url, key, "B", posts)
        draft = "帮我比较这批报价" if costs else "帮我找出重复文件"
        button(a, "记一件事").click()
        box = a.get_by_role("textbox")
        box.fill(draft)
        button(a, "取消").click()
        button(a, "记一件事").click()
        expect(box).to_have_value(draft)
        before = snapshot(a, mode + "草稿")
        # A person with a draft cannot see the preset chips. Look for usable scope details.
        detail = r"预算|总成本|总费用" if costs else r"查重|重复文件.*校验|交接|校验清单"
        check(mode + "草稿能辨认具体范围", bool(re.search(detail, before.replace(draft, ""))))
        objectives = ["按预算比较方案总成本"] if costs else ["找重复文件", "留一份校验清单"]
        for index, objective in enumerate(objectives):
            button(b, "记一件事").click()
            button(b, objective).click()
            button(b, "开始办理").click()
            expect(button(b, "记一件事")).to_be_visible(timeout=20000)
            assert posts.count(("B", "goals", 200)) == index + 1
            if not costs and index == 0:
                a.wait_for_timeout(4000)
                partial = snapshot(a, "只剩清单")
                check("只剩清单时提示剩余范围", "清单" in partial)
        a.wait_for_timeout(5000)
        expect(box).to_have_value(draft)
        after = snapshot(a, mode + "用尽")
        check(mode + "不再承诺执行", not re.search("交给绽”能|开始办理", after))
        check(mode + "用尽后说明现状", bool(re.search("已安排|已经安排|已办理|只.*讨论|仅能讨论|不再|没有可", after)))
        if costs:
            button(b, "记一件事").click()
            b.get_by_role("textbox").fill(objectives[0])
            exact = snapshot(b, "报价原句")
            for kind, text in [("自由输入", after), ("原句", exact)]:
                check("报价用尽" + kind + "指向正确材料", "文件" not in text and "报价" in text.replace(draft, ""))
            check("已安排原句可看任务", bool(re.search("查看任务|返回全部任务|回到任务", exact)))
        send = button(a, "交给绽")
        if send.is_visible() and send.is_enabled():
            send.click()
            a.wait_for_timeout(2500)
            snapshot(a, mode + "点击后")
        print(mode, "POST", posts)
        check(mode + "用尽后不发无效派工", not any(w == "A" and p == "goals" for w, p, _ in posts))
        check(mode + "无重复成功派工", not any(x == ("A", "goals", 200) for x in posts))
        a.context.close()
        b.context.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kit", type=Path)
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    args = parser.parse_args()
    failed = []

    def check(label, passed):
        print("PASS" if passed else "FAIL", label)
        if not passed:
            failed.append(label)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium, args=["--disable-background-networking"])
        print("Chromium", browser.version)
        for costs in (False, True):
            run(browser, args.kit.resolve(), costs, check)
        browser.close()
    print("未通过", len(failed))
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
