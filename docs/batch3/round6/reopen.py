"""Read back a completed rehearsal through a new Chromium session. Never clicks acceptance."""
import hashlib
import json
import os
import sys
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

root, project, out = map(Path, sys.argv[1:4])
port = int(sys.argv[4])
assert json.loads((root / "authority.json").read_text())["rehearsal"] is True
out.mkdir(exist_ok=True, parents=True)
with sync_playwright() as engine:
    browser = engine.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    for width, height in [(390, 844), (1366, 900)]:
        page = browser.new_page(viewport=dict(width=width, height=height),
                                is_mobile=width < 500, has_touch=width < 500)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("response", lambda r: print(r.request.method, r.status, r.url.split("?")[0]))
        page.set_default_timeout(7000)
        page.goto(f"http://127.0.0.1:{port}/stage-e-genui.html")
        page.get_by_label("菜单与对话").click()
        page.get_by_placeholder("输入连接密钥").fill(json.loads((root / ".owner").read_text()))
        page.get_by_role("button", name="连接", exact=True).click()
        tile = page.locator('[data-card-id^="live-ws-"]')
        expect(tile).to_have_count(1)
        page.get_by_label("记一件事").click()
        expect(page.locator(".input-sheet")).to_contain_text("已授权")
        page.screenshot(path=out / f"order-{width}.png")
        page.get_by_text("取消", exact=True).click()
        page.reload()
        tile.dblclick()
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text("演练已签收")
        expect(sheet).to_contain_text("未经确认不会自动复用")
        assert sheet.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.screenshot(path=out / f"accepted-{width}.png", animations="disabled")
        with page.expect_download() as capture:
            sheet.get_by_text("下载完整交付").click()
        artifact = capture.value
        assert artifact.suggested_filename == "SHA256SUMS", artifact.suggested_filename
        expected = "".join(hashlib.sha256(f.read_bytes()).hexdigest() + "  " +
                           f.relative_to(project).as_posix() + "\n"
                           for f in sorted(project.rglob("*"), key=lambda f: f.as_posix()) if f.is_file())
        assert artifact.path().read_bytes() == expected.encode()
        sheet.locator("h3").first.dblclick()
        page.get_by_label("打开快捷轮盘").click()
        page.get_by_role("button", name="成果", exact=True).click()
        page.locator('[data-card-id^="live-del-"]').dblclick()
        expect(sheet).to_contain_text("演练已签收")
        page.screenshot(path=out / f"result-{width}.png", animations="disabled")
        assert not errors, errors
        page.close()
        print(browser.version, width, height, "PASS")
    browser.close()
