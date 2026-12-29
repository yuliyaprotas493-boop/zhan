"""R22 blind 3. Pass the extracted local kit path and viewport, using stable local fixtures."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright
from test_zhan_local_kit import connect, serve

HERE = Path(__file__).resolve().parent
ORIGINAL = "元旦请小李带上楼下的折叠桌，记得先打电话。\n下午两点再确认🙂"
NEXT = "周日跟家里人商量去哪里散步。"
LABEL = re.compile("清空|清除|重写|重填|重来|重新写|重新输入|重新填写|删光|全部删除|删除全部|抹掉|从头写|重置|擦除")


def exercise(browser, url, key, width):
    page, blocked = connect(browser, url, key, width)
    writes = []
    def observe(request):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            writes.append((request.method, urlsplit(request.url).path))
    page.on("request", observe)
    page.get_by_role("button", name="说说我的想法", exact=True).click()
    area = page.locator("textarea:visible")
    area.fill(ORIGINAL)
    expect(area).to_have_value(ORIGINAL)
    page.wait_for_timeout(500)
    print("Visible buttons during composition", page.locator("button:visible").all_inner_texts())
    # Accept equivalent button wording after manual inspection. A label mismatch alone is inconclusive.
    clear = page.get_by_role("button", name=LABEL).first
    assert clear.is_visible(), "No discoverable single-action control. Inspect visible labels."
    expect(clear).to_be_enabled()
    clear.tap() if width < 800 else clear.click()
    expect(area).to_be_visible()
    expect(area).to_have_value("")
    discuss = page.get_by_role("button", name="仅讨论", exact=True)
    expect(discuss).to_be_disabled()
    expect(page.get_by_role("button", name="交给绽", exact=True)).to_be_disabled()
    area.fill(NEXT)
    expect(area).to_have_value(NEXT)
    expect(discuss).to_be_enabled()
    page.wait_for_timeout(500)
    assert not writes and not blocked
    print("Single action emptied input in place, no submission, next text ready")
    discuss.click()
    expect(page.get_by_text(NEXT, exact=True).first).to_be_visible()
    assert ORIGINAL.splitlines()[0] not in page.locator("body").inner_text()
    assert writes == [("POST", "/api/stage-e/deliberations")] and not blocked
    print("Only the new thought was explicitly saved for discussion")
    page.close()


def run(kit, width):
    os.umask(0o077)
    with TemporaryDirectory(dir=HERE) as tmp:
        root = Path(tmp)
        os.environ["TMPDIR"] = tmp
        shutil.copytree(kit, root / "zhan-local")
        print("Browser kit manifest", hashlib.sha256((root/"zhan-local/manifest.json").read_bytes()).hexdigest())
        with sync_playwright() as pw, serve(root, sys.executable) as (url, key):
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
            print("Chromium", browser.version, width, 844)
            try:
                exercise(browser, url, key, width)
            finally:
                browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    run(Path(sys.argv[1]), int(sys.argv[2]))
