"""One owner order. Visit twice, with a real independent reviewer between visits."""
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


ASK = "请帮我比较这几种方案的总成本"


def serve(case):
    tty, slave = pty.openpty()
    args = [sys.executable, str(case / "zhan-local" / "start.py"),
            "--data", str(case / "demo"), "--port", "0"]
    if not (case / "demo").exists():
        args.extend(["--reviewer", str(case / "reviewer.json"), "--compare-costs"])
    proc = subprocess.Popen(args, stdout=slave, env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
    os.close(slave)
    (case / "server.pid").write_text(str(proc.pid))
    with os.fdopen(os.dup(tty), "r", encoding="utf8") as stream:
        for line in stream:
            if "#launch=" in line:
                return proc, line.strip(), tty
    raise RuntimeError("server did not start")


def visit(case, phase, browser, url, width):
    work = case / "demo" / "work"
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
        expect(page.get_by_text("这几种方案，哪种更省钱？", exact=True)).to_be_visible()
        click("看看怎么比")
        field = page.locator("#wish")
        expect(field).to_have_value("按预算比较方案总成本")
        shot("choice")
        field.fill("")
        click("取消")
        click("说说我的想法")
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
        report = sheet.get_by_role("region", name="总成本比较")
        expect(report).to_contain_text("总预算 ¥5,000")
        expect(report).to_contain_text("最低 ¥1,600")
        expect(report.locator(".best")).to_contain_text("租用")
        report.scroll_into_view_if_needed()
        shot("delivery")
        report.get_by_role("button", name="6 个月", exact=False).click()
        expect(report.locator(".best")).to_have_count(2)
        expect(report).to_contain_text("最低 ¥3,100")
        shot("tie")
        slider = report.get_by_role("slider", name="使用月数")
        slider.press("End")
        expect(slider).to_have_value("12")
        expect(report).to_contain_text("最低 ¥3,700")
        expect(report).to_contain_text("超出 ¥1,100")
        expect(report).to_contain_text("超出 ¥1,020")
        expect(report.locator(".best")).to_contain_text("购入")
        for name, source in (("购入", "乙"), ("租用", "甲"), ("定制", "丙")):
            option = report.locator("details").filter(has_text=name)
            option.locator("summary").click()
            expect(option.get_by_text("演练报价" + source)).to_be_visible()
            if name == "租用":
                expect(option).to_contain_text("使用超过 9 个月会超预算")
                option.scroll_into_view_if_needed()
                shot("source")
            option.locator("summary").click()
        with page.expect_download() as download:
            sheet.get_by_text("下载成本报告", exact=True).click()
        assert download.value.suggested_filename == "COSTS.json"
        download.value.save_as(shots / "COSTS.json")
        artifact, = work.glob("goals/*/files/**/COSTS.json")
        assert (shots / "COSTS.json").read_bytes() == artifact.read_bytes()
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
