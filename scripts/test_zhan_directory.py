"""After vite build --config vite.stage-e-genui.config.ts, run with PYTHONPATH=backend."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from test_zhan_local_kit import connect


def exercise(page, work):
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    button("菜单与对话").click()
    button("成员名册").click()
    panel = page.get_by_role("region", name="成员与职责")
    field = panel.get_by_role("searchbox", name="按姓名筛选成员")
    lines = panel.locator(".member-line")
    expect(button("文件核验员 3")).to_be_visible()
    expect(field).to_be_in_viewport()
    expect(button("返回工作台菜单")).to_be_in_viewport()
    for name in ("常设席位", "常驻 BOT", "本地执行成员"):
        expect(panel.get_by_role("region", name=name)).to_be_visible()
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
    if page.viewport_size["width"] == 390:
        page.set_viewport_size({"width": 320, "height": 435})
        expect(button("返回工作台菜单")).to_be_in_viewport()
        expect(field).to_be_in_viewport()
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.set_viewport_size({"width": 390, "height": 844})
    names = lines.evaluate_all("els => els.map(el => el.getAttribute('aria-label'))")
    requests = []
    page.on("request", lambda r: requests.append(urlsplit(r.url).path) if r.method != "GET" else None)

    def check(query):
        field.fill(query)
        expect(lines.locator("span:first-child")).to_have_text([n for n in names if query in n])

    check("一席")
    check("核验员")
    check("")
    button("查看本项目执行成员 ↓").click()
    expect(panel.get_by_role("region", name="本地执行成员")).to_be_focused()
    button("回到开头 ↑").click()
    expect(field).to_be_in_viewport()
    bots = panel.get_by_role("region", name="常驻 BOT")
    toggle = bots.get_by_role("button", name="常驻 BOT")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    check("一席")
    expect(button("兵部一席")).to_be_visible()
    check("")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    field.focus()
    field.dispatch_event("compositionstart")
    page.keyboard.insert_text("he")
    expect(lines).to_have_count(len(names))
    field.fill("核验员")
    field.dispatch_event("compositionend")
    expect(lines).to_have_count(4)
    field.fill("没有这个名字")
    expect(panel.get_by_role("status")).to_contain_text("没有匹配")
    expect(lines).to_have_count(0)
    expect(panel.get_by_role("region")).to_have_count(0)
    check("核验员")
    target = button("文件核验员 3")
    expect(field).to_be_focused()
    for _ in range(6):
        page.keyboard.press("Tab")
        if target.and_(page.locator(":focus")).count():
            break
    expect(target).to_be_focused()
    page.keyboard.press("Enter")
    profile = page.get_by_role("region", name="成员档案")
    expect(profile.get_by_role("heading", name="文件核验员 3")).to_be_visible()
    button("返回成员名册").click()
    expect(target).to_be_focused()
    expect(field).to_have_value("核验员")
    with page.expect_response("**/api/stage-e/directory") as refreshed:
        button("刷新名册").click()
    assert refreshed.value.ok
    expect(lines).to_have_count(4)
    (work / "REVOKED").touch()
    button("刷新名册").click()
    expect(panel.get_by_role("status")).to_contain_text("请检查项目授权")
    expect(field).to_have_count(0)
    expect(lines).to_have_count(0)
    assert not requests
    page.keyboard.press("Escape")
    expect(button("菜单与对话")).to_be_focused()


def run(browser, width):
    with TemporaryDirectory() as folder:
        base = Path(folder)
        work = base / "work"
        project = base / "sample"
        project.mkdir()
        (project / "sample.txt").write_text("sample")
        cmd = [sys.executable, "-B", "-m", "stage_e.project_server", "--workspace", str(work),
               "--project", str(project), "--reviewer", "docs/batch3/round6/evidence/review/reviewer6.json",
               "--port", "0", "--rehearsal", "--trial-no-signer"]
        env = dict(os.environ, CONSOLE_DATA_DIR=str(base / "data"), GENAI_SPANS_DB=str(base / "spans.db"))
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, env=env, text=True)
        try:
            url = proc.stdout.readline().split()[0]
            assert urlsplit(url).hostname == "127.0.0.1"
            page, blocked = connect(browser, url, json.loads((work / ".owner").read_text()), width)
            exercise(page, work)
            assert not blocked
            page.close()
            print(f"PASS {width}", flush=True)
        finally:
            proc.send_signal(signal.SIGINT)
            proc.communicate(timeout=8)


if __name__ == "__main__":
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        for size in (390, 1280):
            run(chromium, size)
        chromium.close()
