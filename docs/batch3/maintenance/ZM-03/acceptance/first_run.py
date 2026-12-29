"""ZM-03. Run with python3 -IB against a verified, extracted Linux kit."""
import json
import os
import pty
import re
import select
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

IDEA = "周末想去公园画树"
MISSING = "所需目录、工单或回执尚不可用。请核对路径和工单进度。"


@contextmanager
def serve(app, root, mode, report):
    # Same PTY handoff as scripts/test_zhan_project_kit.py. No inspection of
    # owner files, cookies, request bodies, URL fragments or launch file contents.
    home = root.parents[3] if mode == "default" else root.parent
    helper = home / "handoff"
    helper.write_text('#!/bin/sh\necho "$1"\n')
    helper.chmod(0o700)
    env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=str(home),
               TMPDIR=str(home), BROWSER=str(helper) + " %s")
    master, slave = pty.openpty()
    try:
        args = [] if mode == "default" else ["start", "--data", root, mode]
        proc = subprocess.Popen([sys.executable, "-IB", app, *args],
                                env=env, stdout=slave, stderr=subprocess.PIPE)
    finally:
        os.close(slave)
    try:
        end = time.monotonic() + 50
        buf = b""
        def handoffs():
            nonlocal buf
            while True:
                assert select.select([master], [], [], max(0, end-time.monotonic()))[0]
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    report["exit"] = proc.wait(timeout=5)
                    if proc.stderr.read().strip() == MISSING.encode():
                        report["reason"] = MISSING
                    raise RuntimeError
                buf += chunk
                lines = buf.split(b"\n")
                buf = lines.pop()
                for line in lines:
                    if line.startswith(b"file:///") and mode == "--browser":
                        yield line.strip().decode()
                    elif line.startswith(b"http://127.0.0.1:") and b"/stage-e-genui.html#launch=" in line:
                        yield line.strip().decode()
        yield handoffs()
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        try:
            proc.communicate(timeout=35)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        report["exit"] = proc.returncode
        report["created"] = root.exists()
        if sys.exc_info()[0] is None:
            assert proc.returncode == 0


def roster(page, button):
    button("菜单与对话").click()
    with page.expect_response("**/api/stage-e/directory") as directory:
        button("成员名册").click()
    assert directory.value.ok
    data = directory.value.json()
    seats = data["seats"]
    assert len(seats) == len({r["id"] for r in seats}) == 7
    assert not any(m.get("receipts") for m in data["operators"])
    panel = page.get_by_role("region", name="常设席位")
    expect(panel).to_contain_text(re.compile("授权|未派工|不代表"))
    identities = {}
    for seat in seats:
        name = seat["name"]
        with page.expect_response("**/api/stage-e/members/*") as profile:
            panel.get_by_role("button", name=name, exact=True).click()
        assert profile.value.ok
        member = profile.value.json()
        assert member["id"] == (seat["holder"] or seat["founder"])
        assert member["name"] and member["purpose"]
        assert not member["current"] and not member["history"]
        identities[seat["id"]] = (name, seat["holder"], seat["founder"], member["id"],
                                  member["name"], member["purpose"])
        view = page.get_by_role("region", name="成员档案")
        expect(view.get_by_role("heading", name=member["name"], exact=True)).to_be_visible()
        expect(view).to_contain_text(member["purpose"])
        button("返回成员名册").click()
    button("返回工作台菜单").click()
    return identities


def exercise(browser, handoffs, cold, width, result, previous, terminal):
    target = next(handoffs)
    started = time.monotonic()
    context = browser.new_context(service_workers="block", viewport=dict(width=width, height=844),
                                  has_touch=width<800, is_mobile=width<800)
    blocked, posts = [], []
    origins = set()
    expected = ["/api/stage-e/launch"] + ([] if cold else ["/api/stage-e/deliberations"])

    def guard(route):
        req = route.request
        u = urlsplit(req.url)
        if req.url == target and u.scheme == "file" and req.method == "GET":
            return route.continue_()
        if u.scheme == "http" and re.fullmatch(r"127\.0\.0\.1:\d+", u.netloc):
            origins.add(u.netloc)
            if len(origins) == 1 and "token=" not in u.query:
                if req.method in ("GET", "HEAD"):
                    return route.continue_()
                if req.method == "POST" and expected[len(posts):][:1] == [u.path]:
                    posts.append(u.path)
                    return route.continue_()
        blocked.append(True)
        route.abort()

    def deny_socket(socket):
        blocked.append(True)
        socket.close()

    try:
        context.route("**/*", guard)
        context.route_web_socket("**/*", deny_socket)
        page = context.new_page()
        page.set_default_timeout(16000)
        page.on("pageerror", lambda _: blocked.append(True))
        button = lambda name: page.get_by_role("button", name=name, exact=True)
        result["stage"] = "连接 V9"
        with page.expect_response("**/api/stage-e/launch") as connected:
            try:
                page.goto(target, wait_until="commit")
            except Exception as exc:
                if not (terminal and target.startswith("file:///") and not posts and
                        "net::ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc)):
                    raise
                result["direct"] = "net::ERR_BLOCKED_BY_ADMINISTRATOR"
                result["stage"] = "同一终端接续"
                link = next(handoffs)
                assert link.startswith("http://127.0.0.1:")
                result["relaySeconds"] = round(time.monotonic()-started, 2)
                page.goto(link, wait_until="commit")
            else:
                if target.startswith("file:///"):
                    result["direct"] = "交接页已打开"
        assert connected.value.ok
        expect(button("菜单与对话")).to_be_visible()
        assert page.evaluate("!location.hash")
        page.evaluate("""() => {
            window.qaClicks = 0;
            document.addEventListener("click", e => { if(e.isTrusted) window.qaClicks++; }, true)
        }""")
        if cold:
            button("菜单与对话").click()
            result["stage"] = "冷开搜索"
            page.get_by_role("searchbox", name="搜索工作台").fill(IDEA)
            hit = page.get_by_role("group", name="搜索结果").get_by_role("button")
            expect(hit).to_have_count(1)
            expect(hit).to_contain_text(IDEA)
            hit.click()
        else:
            result["stage"] = "开工条件"
            entry = button(re.compile("^(记一件事|说说我的想法|写下想法)$")).first
            expect(entry).to_be_visible()
            info = page.locator("body").inner_text()
            result["entry"] = entry.get_attribute("aria-label") or entry.inner_text()
            assert result["entry"] in ("记一件事", "说说我的想法", "写下想法")
            entry.click()
            page.locator("textarea:visible").fill(IDEA)
            info += "\n" + page.locator("body").inner_text()
            for pattern in ("源码|源文件|原件", "工程|作者", "独审|独立审", "需|缺|准备|提供|尚未"):
                assert re.search(pattern, info)
            result["stage"] = "仅讨论"
            with page.expect_response("**/api/stage-e/deliberations") as saved:
                button("仅讨论").click()
            assert saved.value.ok and saved.value.json()["actionAllowed"] is False
        result["stage"] = "原话与未执行状态"
        topic = page.locator(".discussion")
        expect(topic.get_by_text(IDEA, exact=True).first).to_be_visible()
        expect(topic).to_contain_text(re.compile("未开始执行|未派工|未执行|没有派工|不会执行|未开工"))
        result["ideaClicks"] = page.evaluate("window.qaClicks")
        if terminal or cold:
            result["stage"] = "七席与档案"
            button("返回").click()
            identities = roster(page, button)
            if cold and terminal:
                assert previous == identities
                result["sameSeats"] = len(identities)
            result["totalClicks"] = page.evaluate("window.qaClicks")
            previous = identities
        assert posts == expected
        return previous
    finally:
        context.close()
        result["blockedOrErrors"] = len(blocked)
        result["writes"] = len(posts)
        assert not blocked


def no_work(root):
    assert not any((root / "desk/goals").glob("g-*"))
    assert not any((root / "work/goals").glob("g-*"))
    for pattern in ("order-*.json", "trial-*.json", "*.sig", "engineer.json", "reviewer.json"):
        assert not any(root.rglob(pattern))
    for file in root.rglob("spans.sqlite3"):
        with sqlite3.connect(file.as_uri()+"?mode=ro", uri=True) as db:
            assert not db.execute("SELECT 1 FROM spans LIMIT 1").fetchone()


def main(app):
    os.umask(0o077)
    check = subprocess.run([sys.executable, "-IB", app, "check"], capture_output=True, timeout=90)
    assert check.returncode == 0
    version = json.loads(check.stdout)["revision"]
    assert re.fullmatch("[a-f0-9]{40}", version)
    print("check", version, flush=True)
    failed = False
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True,
                                     args=["--disable-background-networking", "--no-proxy-server"])
        print("Chromium", browser.version, flush=True)
        terminal = "--with-terminal" in sys.argv[2:]
        modes = [("--link", 390), ("--browser", 1280)]
        if terminal:
            modes.append(("default", 390))
        for mode, width in modes:
            with TemporaryDirectory() as folder:
                root = Path(folder).resolve()/(".local/share/zhan/personal" if mode == "default" else "new")
                identities = None
                for cold in (False, True):
                    result = dict(mode=mode, width=width, cold=cold, stage="启动")
                    try:
                        with serve(app, root, mode, result) as handoffs:
                            identities = exercise(browser, handoffs, cold, width, result, identities, terminal)
                        result["stage"] = "核对本地记录"
                        no_work(root)
                        result["stage"] = "通过"
                    except Exception as exc:
                        result["failure"] = type(exc).__name__
                        if "net::ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                            result["kind"] = "net::ERR_BLOCKED_BY_ADMINISTRATOR"
                        failed = True
                        break
                    finally:
                        print(json.dumps(result, ensure_ascii=False), flush=True)
        browser.close()
    return int(failed)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("必须启用断言")
    try:
        sys.exit(main(Path(sys.argv[1]).resolve(strict=True)))
    except Exception as error:
        sys.exit(type(error).__name__)
