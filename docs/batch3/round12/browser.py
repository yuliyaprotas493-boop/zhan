"""Two real browser visits separated by an independent review. Never sign or accept."""
import json
import os
from pathlib import Path
import sys
import pty
import signal
import subprocess
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright


def serve(case):
    master, slave = pty.openpty()
    args = [sys.executable, "-m", "stage_e.project_server", "--workspace", str(case / "work"),
            "--project", str(case / "input"), "--organization", str(case / "org"),
            "--reviewer", str(case / "reviewer.json"), "--duplicates", "--rehearsal",
            "--manage-seats", "--link", "--port", "0"]
    proc = subprocess.Popen(args, stdout=slave)
    os.close(slave)
    (case / "server.pid").write_text(str(proc.pid))
    with os.fdopen(master, "r", encoding="utf8") as tty:
        try:
            for line in tty:
                if "#launch=" in line:
                    return proc, line.strip(), os.dup(master)
        except OSError as exc:
            raise RuntimeError("no local browser link") from exc
    raise RuntimeError("server failed to start")


def visit(case, phase, chromium, uri):
    shots = case / "screens"
    shots.mkdir(exist_ok=True)
    work = case / "work"
    assert json.loads((work / "authority.json").read_text())["rehearsal"] is True
    assert not list(work.glob("goals/*/acceptance.json"))
    page = chromium.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True,
                             timezone_id="Asia/Shanghai")
    page.set_default_timeout(8500)
    errors, posts, queries = [], [], []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("dialog", lambda d: (errors.append(d.type), d.dismiss()))

    def record(response):
        url = urlsplit(response.url)
        if url.scheme != "http":
            return
        assert url.hostname == "127.0.0.1"
        if response.request.method == "POST":
            posts.append((url.path.split("/")[-1], response.status))
        queries.append("token=" in url.query or "launch=" in url.query)

    page.on("response", record)

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots / (name + ".png"), animations="disabled")

    try:
        page.goto(uri, wait_until="commit")
    except Exception:
        raise RuntimeError("could not open one-time link") from None
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    assert page.url.endswith("/stage-e-genui.html")
    cookies = [c for c in page.context.cookies() if c["name"] == "stage_e_session"]
    assert len(cookies) == 1 and cookies[0]["httpOnly"] and cookies[0]["sameSite"] == "Strict"
    assert posts == [("launch", 200)]
    page.reload()
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    if phase == "start":
        assert not list(work.glob("goals/*/meta.json"))
        shot("home")
        click("先看看能做什么")
        field = page.locator(".input-sheet input")
        field.fill("我不确定该怎么办")
        click("记下")
        click("现在找重复")
        expect(field).to_have_value("我不确定该怎么办")
        shot("explore")
        assert posts == [("launch", 200)] and not list(work.glob("goals/*/meta.json"))
        field.fill("请帮我找出项目中哪些文件内容相同")
        click("记下")
        expect(page.get_by_text("已送独审，通过后自动继续")).to_be_visible()
        shot("review")
        assert posts == [("launch", 200), ("intent-preview", 200), ("goals", 200)]
        assert len(list(work.glob("goals/*/meta.json"))) == 1
    elif phase == "return":
        click("查看交付")
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text("找到 2 组")
        for label in ("访谈.csv", "访谈表.csv", "方向.md", "方向-副本.md"):
            expect(sheet).to_contain_text(label)
        assert all(hidden not in sheet.inner_text() for hidden in ("说明.txt", "交接/", "研发/"))
        shot("delivery")
        with page.expect_download() as download:
            sheet.get_by_text("下载完整交付").click()
        assert download.value.suggested_filename == "DUPLICATES.json"
        download.value.save_as(shots / "DUPLICATES.json")
        groups = {}
        for source in sorted((case / "input").rglob("*")):
            if source.is_file():
                groups.setdefault(source.read_bytes(), []).append(str(source.relative_to(case / "input")))
        expected = sorted(paths for paths in groups.values() if len(paths) > 1)
        assert json.loads((shots / "DUPLICATES.json").read_bytes()) == dict(filesChecked=5, groups=expected)
        assert posts == [("launch", 200)]
        page.reload()
        page.get_by_label("菜单与对话").click()
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/session") and r.status == 200):
            click("断开连接")
        page.reload()
        expect(page.get_by_role("button", name="连接本机工作台", exact=True)).to_be_visible()
        assert posts == [("launch", 200), ("session", 200)]
    else:
        raise ValueError(phase)
    assert not errors and not any(queries)
    assert not list(work.glob("goals/*/acceptance.json"))
    print(chromium.version, phase, "PASS", posts, "no dialogs, no user acceptance, no credentials in HTTP queries")
    page.close()


if __name__ == "__main__":
    folder, step = sys.argv[1:]
    root = Path(folder).resolve()
    server, link, terminal = serve(root)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
            visit(root, step, browser, link)
            browser.close()
        if step == "start":
            print("Browser closed. Service running for independent review.", flush=True)
            server.wait()
    finally:
        if server.poll() is None:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=10)
        os.close(terminal)
        assert server.returncode == 0
