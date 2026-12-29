"""Run in a fresh isolated rehearsal. No signing or user acceptance."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
    root = Path(temp)
    project = root / "input"
    project.mkdir()
    for name in ("CONTRACT.md", "ports.json"):
        (project / name).write_bytes((Path("docs/batch2") / name).read_bytes())
    work = root / "work"
    proc = subprocess.Popen([sys.executable, "-m", "stage_e.project_server", "--workspace", str(work),
        "--project", str(project), "--reviewer", "docs/batch3/round6/evidence/review/reviewer6.json",
        "--port", "0", "--rehearsal", "--organization", str(root / "org")], stdout=subprocess.PIPE, text=True)
    try:
        url = proc.stdout.readline().split()[0]
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        page.set_default_timeout(6000)
        page.on("response", lambda r: print(r.status, r.url.split("?")[0].split("/")[-1]))
        page.goto(url)
        page.get_by_label("菜单与对话").click()
        page.get_by_placeholder("输入连接密钥").fill(json.loads((work / ".owner").read_text()))
        page.get_by_role("button", name="连接", exact=True).click()
        expect(page.get_by_text("任务", exact=True)).to_be_visible()
        shots = Path(__file__).parent / "evidence"
        shots.mkdir(exist_ok=True)
        def click(name):
            page.get_by_role("button", name=name, exact=True).click()
        def directory(name):
            page.get_by_label("菜单与对话").click()
            click("成员名册")
            panel = page.get_by_role("region", name="成员与职责")
            expect(panel).to_contain_text("常设席位 · 7")
            assert panel.inner_text().count("待任命") == 7
            expect(panel).to_contain_text("常驻 BOT · 14")
            expect(panel).to_contain_text("本地执行成员 · 5")
            assert panel.inner_text().count("候选 · 未上岗") == 14
            page.screenshot(path=shots / (name+".png"), animations="disabled")
            panel.get_by_text("组织制度 · 8 条").click()
            panel.get_by_text("所有重要变化可追溯、可回退").scroll_into_view_if_needed()
            expect(panel.get_by_text("预测偏好不能产生执行权限")).to_be_visible()
            page.screenshot(path=shots / (name+"-rules.png"), animations="disabled")
            panel.get_by_text("文件核验员 4", exact=True).scroll_into_view_if_needed()
            page.screenshot(path=shots / (name+"-team.png"), animations="disabled")
            import re
            counts = list(map(int,re.findall(r"本项目 (\d+) 份回执",panel.inner_text())))
            print(name, counts)
            click("返回工作台菜单")
            page.mouse.click(5,300)
            return counts
        assert directory("before") == [0]*5
        page.get_by_label("记一件事").click()
        page.locator(".input-sheet input").fill("生成项目文件校验清单")
        click("开始办理")
        expect(page.get_by_text("已送独审，通过后自动继续")).to_be_visible()
        counts = directory("after")
        assert sum(counts[1:]) == 2 and counts[0] == 0
        assert not list(work.glob("goals/*/acceptance.json"))
        print(browser.version, "PASS")
        browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=8)
