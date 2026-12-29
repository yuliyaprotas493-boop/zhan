"""In a new, explicitly authorized rehearsal only. No clicks on acceptance."""
import json
import os
from pathlib import Path
import sys
from playwright.sync_api import expect, sync_playwright

step, directory, port, output = sys.argv[1:]
root, shots = Path(directory), Path(output)
assert json.loads((root / "authority.json").read_bytes())["rehearsal"] is True
shots.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
    page = browser.new_page(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
    page.set_default_timeout(6000)
    dialogs, errors, posts = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    def record(r):
        path = r.url.split("?")[0].split("/")[-1]
        print(r.request.method, path, r.status)
        if r.request.method == "POST":
            posts.append(path)
    page.on("response", record)
    page.goto("http://127.0.0.1:" + port + "/stage-e-genui.html")
    def shot(name):
        page.screenshot(path=shots / (name+".png"), animations="disabled")
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()
    click("连接本机工作台")
    page.get_by_placeholder("输入连接密钥").fill(json.loads((root / ".owner").read_text()))
    click("连接")
    if step == "start":
        assert not list(root.glob("goals/*/meta.json"))
        click("先看看能做什么")
        field = page.locator(".input-sheet input")
        field.fill("我还没想好")
        click("记下")
        expect(page.get_by_text("还没有开始", exact=False)).to_be_visible()
        shot("compare")
        click("现在找重复")
        expect(field).to_have_value("我还没想好")
        click("填入这个目标")
        expect(field).to_have_value("查找内容相同的文件")
        click("以后对比变化")
        expect(field).to_have_value("生成项目文件校验清单")
        click("现在找重复")
        expect(field).to_have_value("查找内容相同的文件")
        shot("choose")
        assert posts == ["session"] and not list(root.glob("goals/*/meta.json"))
        click("开始办理")
        expect(page.get_by_text("已送独审，通过后自动继续")).to_be_visible()
        shot("waiting")
        assert posts == ["session", "intent-preview", "goals"]
    elif step == "return":
        click("查看交付")
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text("找到 1 组")
        expect(sheet).to_contain_text("CONTRACT.md")
        expect(sheet).to_contain_text("copy.md")
        assert "ports.json" not in sheet.inner_text()
        shot("delivered")
        with page.expect_download() as download:
            sheet.get_by_text("下载完整交付").click()
        assert download.value.suggested_filename == "DUPLICATES.json"
        download.value.save_as(shots / "DUPLICATES.json")
        assert json.loads((shots / "DUPLICATES.json").read_bytes()) == dict(filesChecked=3, groups=[["CONTRACT.md","copy.md"]])
        assert posts == ["session"]
    assert not dialogs and not errors, (dialogs, errors)
    assert not list(root.glob("goals/*/acceptance.json"))
    browser.close()
    print(browser.version, step, "PASS")
