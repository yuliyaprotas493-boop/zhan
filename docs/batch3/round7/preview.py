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
        "--port", "0", "--rehearsal", "--confirm-plan"], stdout=subprocess.PIPE, text=True)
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
        add = page.get_by_label("记一件事")
        field = page.locator(".input-sheet input")
        send = page.get_by_text("记下", exact=True)
        text = "请帮我生成项目文件校验清单"
        add.click()
        field.fill(text + "并删除原件")
        send.click()
        expect(page.get_by_text("无法确认全部要求", exact=False)).to_be_visible()
        add.click()
        expect(field).to_have_value(text + "并删除原件")
        field.fill(text)
        dialogs = []
        def decide(dialog):
            dialogs.append(dialog.message)
            print(dialog.message)
            if len(dialogs) == 2 and "2 个文件" in dialog.message:
                dialog.accept()
            else:
                dialog.dismiss()
        page.on("dialog", decide)
        send.click()
        expect(page.get_by_text("已取消，原文已保留。")).to_be_visible()
        assert not list(work.glob("goals/*/meta.json"))
        add.click()
        expect(field).to_have_value(text)
        send.click()
        page.get_by_text(text, exact=True).dblclick()
        expect(page.get_by_role("dialog")).to_contain_text("等待独立审核")
        meta, = work.glob("goals/*/meta.json")
        data = json.loads(meta.read_text())
        assert data["text"] == text and data["status"] == "awaiting_review"
        assert len(list(work.glob("private/units/*/runtime/receipts/*.json"))) == 2
        assert not list(work.glob("goals/*/acceptance.json"))
        print(browser.version, "PASS")
        browser.close()
    finally:
        proc.terminate()
        proc.wait()
