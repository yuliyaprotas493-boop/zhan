"""Recheck a trusted local Linux trial. Real pages and SSE, disposable data only."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright


@contextmanager
def tabs(browser, root, width):
    # A normal one-use terminal launch. No reading owner files, browser storage or cookies.
    master, slave = pty.openpty()
    env = dict(HOME=str(root), TMPDIR=str(root), LANG="C.UTF-8", PATH="/usr/bin:/bin")
    proc = subprocess.Popen([sys.executable, "-IBS", "zhan-local/start.py", "--port", "0"],
                            cwd=root, env=env, stdout=slave, stderr=subprocess.DEVNULL)
    os.close(slave)
    context = browser.new_context(viewport=dict(width=width, height=844), is_mobile=width < 800,
                                  has_touch=width < 800, service_workers="block")
    try:
        output = b""
        while not (match := re.search(rb"http://127\.0\.0\.1:[0-9]+/stage-e-genui.html#launch=[\w-]{43}", output)):
            assert select.select([master], [], [], 12)[0], "trial startup timed out"
            output += os.read(master, 4096)
        origin = urlsplit(match[0].decode()).netloc
        blocked = []

        def local(route):
            request = route.request
            url = urlsplit(request.url)
            if (url.netloc == origin and (request.method == "GET" or
                    request.method == "POST" and (url.path in ("/api/stage-e/launch", "/api/stage-e/intent-preview") or
                                                   url.path == "/api/stage-e/deliberations"))):
                return route.continue_()
            blocked.append(request.method)
            return route.abort()

        context.route("**/*", local)
        context.set_default_timeout(8000)
        first = context.new_page()
        try:
            first.goto(match[0].decode())
            expect(button(first, "记一件事")).to_be_visible()
            assert "#" not in first.url
            second = context.new_page()
            second.goto(first.url)
            expect(button(second, "记一件事")).to_be_visible()
        except Exception:
            raise RuntimeError("local connection failed") from None
        del output, match
        yield first, second
        assert not blocked
    finally:
        context.close()
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        proc.wait(timeout=10)
        os.close(master)


def button(page, label):
    return page.get_by_role("button", name=label, exact=True)


def click(page, label):
    button(page, label).click()


WISH = "帮我整理小区活动计划，找人分工，明天给我一份安排"
HIDDEN = "只在详情显示的雪舟演练内容"
UNASSIGNED = re.compile(r"(?:没(?:有)?|未|没有给).{0,9}(?:派|分配|交给成员|成员接|人员接|人接|安排成员)")
NO_START = re.compile(r"(?:不(?:会)?|不能|无法).{0,8}(?:自动|自行|自己).{0,7}(?:开始|开工|处理|启动|执行|继续|派|办理|办事)")
OPTIONS = re.compile(r"(?:可|能|看|了解|查|办).*(?:做|办|任务|范围|文件|选项|事项|核对|查重)")


def record(page, label, hidden=False):
    click(page, "记一件事")
    page.locator(".wish-form textarea").fill(HIDDEN if hidden else WISH)
    if hidden:
        page.get_by_role("checkbox", name="仅讨论，隐藏列表预览").check()
        expect(button(page, "交给绽")).to_have_count(0)
    posts = []

    def observe(response):
        if response.request.method == "POST":
            posts.append((urlsplit(response.url).path.rsplit("/", 1)[-1], response.status))

    page.on("response", observe)
    with page.expect_response(lambda r: r.url.endswith("/deliberations") and r.request.method == "POST") as created:
        click(page, label)
    page.remove_listener("response", observe)
    view = created.value.json()
    assert view["actionAllowed"] is False and view["text"] == (HIDDEN if hidden else WISH)
    assert [h["kind"] for h in view["history"]] == ["create"]
    assert posts == ([("intent-preview", 403)] if label == "交给绽" else []) + [("deliberations", 200)]
    event = view["history"][0]
    if hidden or label == "仅讨论":
        assert "requestedWork" not in event
    if hidden:
        assert view["hidePreview"] is True
    return view["id"], posts, event.get("requestedWork")


def detail(page, image=None):
    dialog = page.get_by_role("dialog", name="详情")
    expect(dialog.get_by_role("button", name="回答这个问题")).to_be_visible()
    expect(dialog).to_contain_text(WISH)
    expect(dialog).not_to_contain_text(HIDDEN)
    text = dialog.inner_text()
    notice = text.split("先想清楚这一点")[0].strip()
    if image:
        page.screenshot(path=image, animations="disabled")
    entry = dialog.get_by_role("button", name=OPTIONS)
    visible = [item.inner_text() for item in entry.all() if item.is_visible() and item.is_enabled()]
    return dict(notice=notice, unassigned=bool(UNASSIGNED.search(notice)),
                noAutoStart=bool(NO_START.search(notice)), entry=visible)


def home(page):
    rows = page.locator("main .wish-row")
    expect(rows).to_have_count(3)
    expect(rows.filter(has_text="已隐藏的想法")).to_have_count(1)
    expect(page.locator("body")).not_to_contain_text(HIDDEN)
    return rows.filter(has_text=WISH)


def compare(browser, root, out, width):
    report = {}
    with tabs(browser, root, width) as (a, b):
        ids = {}
        for page, label, key in [(a, "交给绽", "attempt"), (b, "仅讨论", "discussion")]:
            topic, posts, requested = record(page, label)
            report[key] = dict(posts=posts, requestedWork=requested, **detail(page, out / (key + ".png")))
            ids[topic] = key
        assert len(ids) == 2
        click(b, "返回")
        _, report["hiddenPosts"], _ = record(b, "仅讨论", True)
        expect(b.locator(".discussion")).to_contain_text(HIDDEN)
        click(b, "返回")
        expect(b.locator("main")).to_contain_text("已隐藏的想法")
        expect(b.locator("body")).not_to_contain_text(HIDDEN)
        click(b, "菜单与对话")
        b.get_by_role("searchbox", name="搜索工作台").fill("雪舟")
        expect(b.get_by_text("无匹配项")).to_be_visible()
        report["hiddenInMenu"] = True

    # Real service restart, new cookies and a clean browser context.
    reopened = {}
    with tabs(browser, root, width) as (a, b):
        for index, page in enumerate((a, b)):
            rows = home(page)
            expect(rows).to_have_count(2)
            with page.expect_response(lambda r: r.request.method == "GET"
                                      and r.url.rsplit("/", 1)[-1] in ids) as received:
                rows.nth(index).press("Enter")
            view = received.value.json()
            key = ids[view["id"]]
            assert view["actionAllowed"] is False and view["revision"] == 1
            reopened[key] = dict(requestedWork=view["history"][0].get("requestedWork"), **detail(page))
            if key == "attempt":
                attempted = page
        assert set(reopened) == {"attempt", "discussion"}
        report["reopened"] = reopened
        actions = attempted.get_by_role("dialog", name="详情").get_by_role("button", name=OPTIONS)
        options = [item for item in actions.all() if item.is_visible() and item.is_enabled()]
        report["choices"] = []
        after = []
        attempted.on("request", lambda r: after.append(r.method) if r.method != "GET" else None)
        if len(options) == 1:
            options[0].click()
            choices = attempted.get_by_role("button", name=re.compile("核对交接资料|找重复文件|留一份校验清单"))
            expect(choices.first).to_be_visible()
            report["choices"] = [item.inner_text() for item in choices.all() if item.is_visible() and item.is_enabled()]
            expect(attempted.locator("body")).not_to_contain_text(HIDDEN)
            assert not attempted.locator("textarea").evaluate_all(
                "(items, wish) => items.some(x => x.value.includes(wish))", WISH)
            attempted.screenshot(path=out / "choices.png", animations="disabled")
        with a.expect_response(lambda r: r.url.endswith("/workspaces") and r.request.method == "GET") as state:
            a.reload()
        active = state.value.json()
        assert not after
        report["subsequentWrites"] = len(after)
        assert active["workspaces"] == [] and active["trialNoSigner"]
        report["tasks"] = len(active["workspaces"])

    checks = {}
    for mode, observed in [("fresh", report), ("reopened", reopened)]:
        attempt, voluntary = observed["attempt"], observed["discussion"]
        checks[mode] = attempt["unassigned"] and attempt["noAutoStart"]
        checks[mode + "Distinct"] = attempt["notice"] != voluntary["notice"]
        checks[mode + "Event"] = attempt["requestedWork"] is True and voluntary["requestedWork"] is None
        checks[mode + "Entry"] = len(attempt["entry"]) == 1
    checks["availableChoices"] = len(report["choices"]) == 3
    return dict(report, checks=checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("dest", type=Path)
    parser.add_argument("--width", type=int, default=390)
    args = parser.parse_args()
    if not __debug__ or sha256(args.archive.read_bytes()).hexdigest() != args.sha256:
        raise SystemExit("Use an approved local archive with its expected SHA-256 and enable assertions")
    args.dest.mkdir(mode=0o700, parents=True)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        with ZipFile(args.archive) as kit:
            revision = json.loads(kit.read("zhan-local/manifest.json"))["revision"]
            kit.extractall(root)
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            result = dict(revision=revision, sha256=args.sha256, chromium=browser.version, width=args.width,
                          **compare(browser, root, args.dest, args.width))
        finally:
            browser.close()
    (args.dest / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(revision, result["checks"])
    if not all(result["checks"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
