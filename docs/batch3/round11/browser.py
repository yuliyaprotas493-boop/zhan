"""Local rehearsal only. Use a temporary project and a public key with no signer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright


def run(root, browser, shots, width):
    project, work = root / "input", root / "work"
    project.mkdir(parents=True)
    for name in ("CONTRACT.md", "ports.json"):
        (project / name).write_bytes((Path("docs/batch2") / name).read_bytes())
    args = [sys.executable, "-m", "stage_e.project_server", "--workspace", str(work),
            "--project", str(project), "--reviewer", "docs/batch3/round6/evidence/review/reviewer6.json",
            "--port", "0", "--rehearsal", "--organization", str(root / "org"), "--manage-seats"]
    page = browser.new_page(viewport={"width": width, "height": 844 if width < 1000 else 920},
                            is_mobile=width < 1000, has_touch=width < 1000, timezone_id="Asia/Shanghai")
    page.set_default_timeout(7000)
    issues = []
    page.on("pageerror", lambda err: issues.append(str(err)))
    page.on("dialog", lambda d: (issues.append(d.message), d.dismiss()))

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        assert not page.locator(".member-panel:visible").evaluate_all(
            "(xs) => xs.some(x => x.scrollWidth > x.clientWidth + 1)")
        if width == 390:
            page.screenshot(path=shots / (name + ".png"), animations="disabled")

    def connect():
        page.goto(proc.stdout.readline().split()[0])
        click("连接本机工作台")
        page.get_by_placeholder("输入连接密钥").fill(json.loads((work / ".owner").read_text()))
        click("连接")
        expect(page.get_by_text("任务", exact=True)).to_be_visible()
        page.get_by_label("菜单与对话").click()
        click("成员名册")

    def change(name, value=None):
        click(name)
        if name == "改名":
            page.get_by_label("新名字").fill(value)
        if name == "调岗":
            page.get_by_label("任职席位").select_option(label=value)
        click("确认" + name)
        expect(page.get_by_text("变更已记录。", exact=True)).to_be_visible()
        expect(page.get_by_text("最近任期记录", exact=True)).to_be_visible()

    def stop():
        proc.terminate()
        proc.wait(timeout=10)
        proc.stdout.close()

    proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True)
    try:
        connect()
        click("总架构师")
        change("改名", "知秋")
        expect(page.get_by_text("知秋", exact=True)).to_be_visible()
        change("任命")
        expect(page.get_by_text("现任总架构师", exact=True)).to_be_visible()
        change("暂停任职")
        expect(page.get_by_text("暂停任职，保留总架构师")).to_be_visible()
        shot("paused")
        page.goto("about:blank")
        stop()
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True)
        connect()
        expect(page.get_by_text("暂停任职 · 知秋")).to_be_visible()
        click("总架构师")
        change("恢复任职")
        change("调岗", "执行总管")
        expect(page.get_by_text("现任执行总管", exact=True)).to_be_visible()
        shot("tenure")
        click("返回成员名册")
        expect(page.get_by_text("现任 · 知秋")).to_be_visible()
        shot("directory")
        click("查看知秋的档案 →")
        change("解除任命")
        expect(page.get_by_text("暂无常设任命")).to_be_visible()
        click("返回成员名册")
        click("返回工作台菜单")
        page.locator(".scrim").click(position={"x":5, "y":300})
        assert not list(work.glob("goals/*/meta.json"))
        page.get_by_label("记一件事").click()
        page.locator(".input-sheet input").fill("生成项目文件校验清单")
        click("开始办理")
        expect(page.get_by_text("已送独审，通过后自动继续")).to_be_visible()
        page.get_by_label("菜单与对话").click()
        click("成员名册")
        click("查看本项目执行成员 ↓")
        click("文件核验员 1")
        panel = page.get_by_role("region", name="成员档案")
        expect(panel).to_contain_text("已结算")
        expect(panel).to_contain_text("最近回执")
        expect(panel).to_contain_text("核验文件")
        assert not any(s in panel.inner_text() for s in ("mem_", "/workspace/", "Bearer ", "g-"))
        shot("work")
        click("打开这项任务 →")
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text("生成项目文件校验清单")
        shot("link")
        click("文件核验员 1 · 1 份")
        expect(panel).to_contain_text("已结算 1 步")
        assert not issues, issues
        assert not list(work.glob("goals/*/acceptance.json"))
        print(width, "PASS: rename, appoint, pause, restart, resume, transfer, release, Rust, profile, task")
    finally:
        page.close()
        stop()


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        print(browser.version, flush=True)
        for w in (390, 320, 1366):
            run(Path(temp) / str(w), browser, output, w)
        browser.close()
