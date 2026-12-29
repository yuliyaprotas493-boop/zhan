"""Check the missing reviewer path in the installed touch UI."""
import os, sys, traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0, str(Path(__file__).parent.resolve()))
from try_shelf import button, session, first_run, fixtures, record, TITLE, log, safe


def test(app, base, browser):
    src, ids = fixtures(app, base)
    profile = base / ".local/share/zhan/personal"
    with session(browser, app, profile, 390, src, ids) as page:
        record(page)
        button(page, "返回").tap()
        button(page, "工程项目").tap()
        button(page, "新建工程").tap()
        page.locator("input[type=text]").fill(TITLE)
        page.locator("input[type=number]").fill("2")
        files = page.locator("input[type=file]")
        files.nth(1).set_input_files(src)
        files.nth(2).set_input_files(ids["engineer"])
        submit = button(page, "核对授权范围")
        if submit.is_enabled():
            submit.tap()
        page.wait_for_timeout(850)
        log("缺独审员", safe(page.locator("body").inner_text().replace("\n", " ")))
        if files.count() == 4:
            log("独审员栏原生提示", safe(files.nth(3).evaluate("e=>e.validationMessage")))
            files.nth(3).set_input_files(dict(name="public.json", mimeType="application/json", buffer=b"{}"))
            if submit.is_enabled():
                submit.tap()
            page.wait_for_timeout(850)
            log("空对象", safe(page.locator("body").inner_text().replace("\n", " ")))
        expect(button(page, "授权并新建工程")).to_have_count(0)
    first_run.no_work(profile)
    assert not list(base.rglob("project.json"))
    log("个人空间未派工，未创建工程")


if __name__ == "__main__":
    try:
        assert __debug__ and os.nice(0) >= 9
        os.umask(0o077)
        expect.set_options(timeout=30000)
        with TemporaryDirectory() as tmp, sync_playwright() as pw:
            os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp+"/.local/share", TMPDIR=tmp)
            b = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True,
                                   args=["--disable-background-networking", "--no-proxy-server"])
            test(Path(sys.argv[1]).resolve(), Path(tmp), b)
            b.close()
    except Exception as exc:
        log(type(exc).__name__, [(Path(x.filename).name, x.lineno) for x in traceback.extract_tb(exc.__traceback__)][:5])
        sys.exit(1)
