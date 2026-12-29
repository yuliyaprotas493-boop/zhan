"""One owner order. Visit twice, with a real independent reviewer between visits."""
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import signal
import subprocess
import sys
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ASK = "请帮我检查这些文件，准备交接"


def serve(case):
    tty, slave = pty.openpty()
    args = [sys.executable, "-m", "stage_e.project_server", "--workspace", str(case / "work"),
            "--project", str(case / "input"), "--organization", str(case / "org"),
            "--reviewer", str(case / "reviewer.json"), "--duplicates", "--rehearsal",
            "--handover-check", "--manage-seats", "--deliberations", "--link", "--port", "0"]
    proc = subprocess.Popen(args, stdout=slave)
    os.close(slave)
    (case / "server.pid").write_text(str(proc.pid))
    with os.fdopen(os.dup(tty), "r", encoding="utf8") as stream:
        for line in stream:
            if "#launch=" in line:
                return proc, line.strip(), tty
    raise RuntimeError("server did not start")


def expected(source):
    sums, peers = "", {}
    for path in sorted((f for f in source.rglob("*") if f.is_file()), key=lambda f: f.as_posix()):
        name = path.relative_to(source).as_posix()
        data = path.read_bytes()
        peers.setdefault(data, []).append(name)
        sums += sha256(data).hexdigest() + "  " + name + "\n"
    groups = sorted(group for group in peers.values() if len(group) > 1)
    report = dict(filesChecked=sum(len(g) for g in peers.values()), groups=groups)
    files = {"SHA256SUMS": sums, "DUPLICATES.json": json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n"}
    combined = json.dumps(files, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    return {**files, "HANDOVER.json": combined}


def visit(case, phase, browser, url, width):
    work = case / "work"
    shots = case / "screens"
    shots.mkdir(exist_ok=True)
    assert json.loads((work / "authority.json").read_bytes())["rehearsal"] is True
    assert not list(work.glob("goals/*/acceptance.json"))
    page = browser.new_page(viewport={"width": width, "height": 844 if width > 320 else 660},
                            is_mobile=width < 800, has_touch=width < 800, timezone_id="Asia/Shanghai")
    page.set_default_timeout(10000)
    posts, errors = [], []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("dialog", lambda d: (errors.append(d.type), d.dismiss()))

    def record(response):
        route = urlsplit(response.url)
        if route.scheme != "http":
            return
        assert route.netloc == urlsplit(url).netloc and not any(k in route.query for k in ("token=", "launch="))
        if response.request.method == "POST":
            posts.append((route.path.split("/")[-1], response.status))

    page.on("response", record)

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots / (str(width) + "-" + name + ".png"), animations="disabled")

    try:
        page.goto(url, wait_until="commit")
    except Exception:
        raise RuntimeError("could not open one-time link") from None
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    assert page.url.endswith("/stage-e-genui.html")
    cookies = [c for c in page.context.cookies() if c["name"] == "stage_e_session"]
    assert len(cookies) == 1 and cookies[0]["httpOnly"] and cookies[0]["sameSite"] == "Strict"
    page.reload()
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    assert posts == [("launch", 200)]
    if phase == "start":
        assert not list(work.glob("goals/*/meta.json"))
        shot("home")
        click("说说我的想法")
        click("核对交接资料")
        field = page.locator("#wish")
        expect(field).to_have_value("交接前查重并生成校验清单")
        shot("choice")
        field.fill(ASK)
        shot("wish")
        started = monotonic()
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/goals")) as response:
            click("交给绽")
        view = response.value.json()
        assert response.value.status == 200 and view["text"] == ASK and view["status"] == "running", view["status"]
        assert posts == [("launch", 200), ("intent-preview", 200), ("goals", 200)]
        print("Click to admission, including UI, ms", round((monotonic() - started) * 1000, 2))
        page.close()
        meta = json.loads((work / "goals" / view["id"] / "meta.json").read_bytes())
        print("Browser closed. Status", meta["status"], "receipts", len(meta["receipts"]), flush=True)
    elif phase == "return":
        click("查看交付")
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text("找到 2 组")
        for label in ("访谈.csv", "访谈表.csv", "方向.md", "方向-副本.md"):
            expect(sheet).to_contain_text(label)
        assert all(hidden not in sheet.inner_text() for hidden in ("说明.txt", "交接/", "研发/"))
        shot("delivery")
        originals = expected(case / "input")
        for label, name in [("下载查重报告", "DUPLICATES.json"), ("下载校验清单", "SHA256SUMS"),
                            ("下载完整交付", "HANDOVER.json")]:
            with page.expect_download() as download:
                sheet.get_by_text(label, exact=True).click()
            assert download.value.suggested_filename == name
            download.value.save_as(shots / name)
            assert (shots / name).read_bytes() == originals[name].encode()
        assert posts == [("launch", 200)]
        page.reload()
        expect(page.get_by_text("查看交付", exact=True)).to_be_visible()
        page.get_by_label("菜单与对话").click()
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/session") and r.status == 200):
            click("断开连接")
        page.reload()
        expect(page.get_by_role("button", name="连接本机工作台", exact=True)).to_be_visible()
        assert posts == [("launch", 200), ("session", 200)]
        page.close()
    else:
        raise ValueError(phase)
    assert not errors and not list(work.glob("goals/*/acceptance.json"))
    print(browser.version, width, phase, "PASS", posts, "no prompts, no owner acceptance", flush=True)


def run(case, step, width):
    server, link, terminal = serve(case)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
            visit(case, step, browser, link, width)
            browser.close()
        if step == "start":
            print("Waiting for real independent review.", flush=True)
            server.wait()
    finally:
        if server.poll() is None:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=15)
        os.close(terminal)
        assert server.returncode == 0


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), sys.argv[2], int(sys.argv[3]))
