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
from time import monotonic
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

KIT = "cc2fc0a7294ca7484d0bb16e96a49e0bb3c2582980e8d9451259c249145eaf7b"
RESULT = "演练笔记蓝鸟起飞"
TARGET = "要不要再去高原听歌"
DRAFT = "留住这段话"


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
                    request.method == "POST" and (url.path == "/api/stage-e/launch" or
                                                   url.path.startswith("/api/stage-e/deliberations")))):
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


def save(page, label, suffix="/events", code=200):
    with page.expect_response(lambda r: r.url.endswith(suffix) and r.request.method == "POST") as sent:
        click(page, label)
    response = sent.value
    assert response.status == code, response.status
    if code == 200:
        view = response.json()
        assert view["actionAllowed"] is False
        return view
    return response.request.post_data_json


def create(page, text):
    click(page, "记一件事")
    page.locator(".wish-form textarea").fill(text)
    return save(page, "仅讨论", "/deliberations")


def confirm(page, label, accept):
    dialogs = []
    page.once("dialog", lambda d: (dialogs.append(d.type), d.accept() if accept else d.dismiss()))
    if label == "Esc":
        page.keyboard.press("Escape")
    elif accept and label == "恢复列表预览":
        save(page, label)
    else:
        click(page, label)
    assert dialogs == ["confirm"]


def exercise(a, b, out):
    create(a, "安排小区活动")
    click(a, "添加做法")
    a.get_by_label("写一个值得比较的做法").fill("去高原听歌")
    save(a, "加入比较")
    click(a, "考虑这个")
    save(a, "记下这次选择")
    click(a, "记录实际结果")
    a.get_by_label("实际发生了什么？").fill(RESULT)
    save(a, "保存结果")
    click(a, "下次提醒我")
    save(a, "保存提醒")
    target = create(b, TARGET)
    endpoint = "/deliberations/" + target["id"]
    marker = b.get_by_text(RESULT, exact=True)
    expect(marker).to_be_visible()
    assert len(target["reminderMatches"]) == 1
    title = b.locator(".discussion .card-title").first
    edit = b.locator(".wish-editor")
    field = edit.locator("textarea")
    original = target["advice"]["question"]
    draft = b.locator(".discussion article").filter(has_text="未写入的内容")

    def check_edit():
        expect(field).to_have_value(DRAFT)
        expect(edit.locator("p").first).to_have_text(original)
        expect(b.locator(".discussion .wish-question").first).to_have_text(original)

    def begin():
        click(b, "回答这个问题")
        field.fill(DRAFT)
        check_edit()

    def refresh(action, expected, *, editing=True, stale=False):
        # Observe the product's own automatic GET. Do not synthesize focus or force a reload.
        # The preceding event can still be in flight. Ignore older snapshots.
        replies = []

        def capture(r):
            if r.request.method == "GET" and r.url.endswith(endpoint):
                replies.append(r)

        b.on("response", capture)
        try:
            if action == "恢复列表预览":
                confirm(a, action, True)
            else:
                save(a, action)
            deadline = monotonic() + 8
            while monotonic() < deadline:
                if not replies:
                    b.wait_for_timeout(50)
                    continue
                reply = replies.pop(0)
                assert reply.status == 200
                view = reply.json()
                if len(view["reminderMatches"]) == expected and (not stale or view["history"][-1]["kind"] == "answer"):
                    break
            else:
                raise AssertionError("未收到相应变化 " + action)
        finally:
            b.remove_listener("response", capture)
        b.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        if expected and not stale:
            expect(marker).to_be_visible()
        else:
            print("期望清除提醒，读回", expected, "页面", marker.count(), flush=True)
            expect(b.locator(".wish-recalled")).to_have_count(0)
            expect(marker).to_have_count(0)
        if editing:
            check_edit()
        print(action, "B", view["status"], view["revision"], "读回", expected, "页面", marker.count())
        return view

    begin()
    refresh("隐藏列表预览", 0)
    title.scroll_into_view_if_needed()
    b.screenshot(path=out / "hidden.png", animations="disabled")
    confirm(b, "Esc", False)
    check_edit()
    print("取消 Esc，原稿保留")
    confirm(a, "恢复列表预览", False)
    expect(button(a, "恢复列表预览")).to_be_enabled()
    expect(marker).to_have_count(0)
    print("拒绝恢复，仍然隐藏")
    refresh("恢复列表预览", 1)
    b.locator(".wish-recalled").screenshot(path=out / "restored.png", animations="disabled")
    refresh("暂时放下", 0)
    refresh("继续考虑", 1)
    refresh("停用提醒", 0)
    click(a, "下次提醒我")
    refresh("保存提醒", 1)
    refresh("隐藏列表预览", 0)
    confirm(b, "取消", True)
    expect(field).to_have_count(0)
    expect(marker).to_have_count(0)
    print("确认取消回答，提醒仍为空")
    refresh("恢复列表预览", 1, editing=False)
    begin()

    click(a, "返回")
    a.locator("main .wish-row").filter(has_text=TARGET).first.press("Enter")
    paused = refresh("暂时放下", 0, editing=False)
    assert paused["status"] == "paused"
    expect(draft).to_contain_text(DRAFT)
    expect(draft).to_contain_text(original)
    expect(field).to_have_count(0)
    print("目标暂停，未写入的内容保留问题和回答")
    resumed = save(b, "继续考虑")
    assert [h["kind"] for h in resumed["history"]] == ["create", "pause", "resume"]
    expect(marker).to_be_visible()
    confirm(b, "关闭原稿", False)
    expect(draft).to_contain_text(DRAFT)
    expect(draft).to_contain_text(original)
    print("目标恢复，拒绝关闭原稿，保留问题和回答。历史", [h["kind"] for h in resumed["history"]])
    draft.screenshot(path=out / "resumed.png", animations="disabled")
    confirm(b, "关闭原稿", True)

    begin()
    click(a, "回答这个问题")
    earlier = "先看画还是去读书？"
    a.locator(".wish-editor textarea").fill(earlier)
    latest = refresh("保存回答", 1, stale=True)
    assert latest["advice"]["question"] != original
    assert latest["history"][-1]["question"] == original
    assert latest["history"][-1]["text"] == earlier
    with b.expect_response(lambda r: r.request.method == "GET" and r.url.endswith(endpoint)) as readback:
        sent = save(b, "保存回答", code=409)
    assert sent["expectedRevision"] == resumed["revision"] < latest["revision"]
    assert sent["question"] == original and sent["text"] == DRAFT
    assert readback.value.json()["history"] == latest["history"]
    expect(draft).to_contain_text(original)
    expect(draft).to_contain_text(DRAFT)
    expect(b.locator(".discussion .wish-question").first).to_have_text(latest["advice"]["question"])
    draft.scroll_into_view_if_needed()
    b.screenshot(path=out / "conflict.png", animations="disabled")
    print("原问题", original, "→", latest["advice"]["question"])
    print("提交版本", sent["expectedRevision"], "当前版本", latest["revision"], "HTTP 409，原稿保留")
    print("B 历史", [h["kind"] for h in latest["history"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--sha256", default=KIT)
    parser.add_argument("--width", type=int, default=390)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("assertions are required")
    assert sha256(args.archive.read_bytes()).hexdigest() == args.sha256
    args.dest.mkdir(mode=0o700, parents=True)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        with ZipFile(args.archive) as kit:
            print("ZIP", args.sha256, "revision", json.loads(kit.read("zhan-local/manifest.json"))["revision"])
            kit.extractall(root)
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            print("Chromium", browser.version, args.width, "× 844")
            with tabs(browser, root, args.width) as (a, b):
                exercise(a, b, args.dest)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
