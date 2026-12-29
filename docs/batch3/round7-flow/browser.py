"""Real V9 UI rehearsal. Run start and return separately with an independent reviewer."""
import json
import os
from pathlib import Path
import sys
from playwright.sync_api import expect, sync_playwright

step, directory, port, output = sys.argv[1:]
root, shots = Path(directory), Path(output)
assert json.loads((root / "authority.json").read_bytes())["rehearsal"] is True
title = "请帮我生成项目文件校验清单"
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
    expect(page.get_by_text("连接本机工作台", exact=True)).to_be_visible()
    page.screenshot(path=shots / "connect.png", animations="disabled")
    page.get_by_text("连接本机工作台", exact=True).click()
    page.get_by_placeholder("输入连接密钥").fill(json.loads((root / ".owner").read_text()))
    page.get_by_role("button", name="连接", exact=True).click()
    def shot(name):
        page.screenshot(path=shots / (name+".png"), animations="disabled")
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()
    if step in ("start", "explore"):
        assert not list(root.glob("goals/*/meta.json"))
        expect(page.get_by_text("先看看能做什么")).to_be_visible()
        shot("intro")
        click("先看看能做什么")
        field = page.locator(".input-sheet input")
        field.fill("我不知道自己想要什么")
        click("记下")
        expect(page.get_by_text("还没有开始", exact=False)).to_be_visible()
        page.get_by_text("试试看，不动我的文件").click()
        click("把示例改成周二见")
        expect(page.get_by_text("对比结果为内容已改变", exact=False)).to_be_visible()
        shot("explore")
        click("还原示例")
        expect(page.get_by_text("对比结果为内容一致", exact=False)).to_be_visible()
        click("取消")
        assert posts == ["session"] and not list(root.glob("goals/*/meta.json"))
        if step == "explore":
            assert not dialogs and not errors
            browser.close()
            print("explore PASS")
            sys.exit(0)
        page.get_by_label("记一件事").click()
        field.fill(title)
        click("记下")
        expect(page.get_by_text("已送独审，通过后自动继续")).to_be_visible()
        shot("waiting")
        assert posts == ["session", "intent-preview", "goals"], posts
    elif step == "return":
        click("查看交付")
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text("下载完整交付")
        expect(sheet).to_contain_text("演练签收")
        shot("delivered")
        with page.expect_download() as download:
            sheet.get_by_text("下载完整交付").click()
        assert download.value.suggested_filename == "SHA256SUMS"
        download.value.save_as(shots / "SHA256SUMS")
        assert posts == ["session"], posts
    assert not dialogs and not errors, (dialogs, errors)
    assert not list(root.glob("goals/*/acceptance.json"))
    browser.close()
    print(browser.version, step, "PASS")
