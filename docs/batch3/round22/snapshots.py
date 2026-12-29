"""Use actual unmodified Linux trial archives for a before/after comparison on disposable data."""
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright, expect
sys.path.append(str(Path(__file__).resolve().parents[1]/"round22-audit"))
from find import seed, menu, BEFORE, AFTER, IDEA, option, connect, serve, NEEDLE


def snap(page, dest, key, blocked, name):
    assert not blocked and key not in page.locator("body").inner_text()
    page.screenshot(path=dest/(name+".png"),animations="disabled")
    return sha256((dest/(name+".png")).read_bytes()).hexdigest()


def capture(browser, url, key, out, enabled):
    result = {}
    page, blocked = connect(browser,url,key,390)
    page.get_by_role("button",name="说说我的想法",exact=True).first.click()
    box = page.locator("textarea:visible")
    text = "我想带孩子在周末去看木棉树，最好能顺路走一段河边。🙂"
    box.fill(text)
    expect(box).to_have_value(text)
    page.wait_for_timeout(380)
    result["count"] = snap(page,out,key,blocked,"count")
    remaining = str(1024-len(text))
    assert (remaining in page.locator("body").inner_text()) == enabled
    assert not blocked
    page.close()
    page, blocked = connect(browser,url,key,390)
    seed(page)
    assert not blocked
    page.close()
    page, blocked = connect(browser,url,key,390)
    expect(page.get_by_text(IDEA,exact=True).first).to_be_visible()
    drawer = menu(page)
    match = drawer.get_by_text(NEEDLE,exact=False).first
    if enabled:
        expect(match).to_be_visible()
    else:
        expect(match).not_to_be_visible()
    assert "旧书" not in drawer.inner_text()
    result["menu"] = snap(page,out,key,blocked,"menu")
    if enabled:
        match.click()
        expect(page.get_by_text(BEFORE,exact=True).first).to_be_visible()
        option(page,AFTER)
        expect(page.locator("textarea:visible")).to_have_count(0)
        assert not blocked
        page.close()
        page, blocked = connect(browser,url,key,390)
        expect(page.get_by_text(IDEA,exact=True).first).to_be_visible()
        menu(page).get_by_text(NEEDLE,exact=False).first.click()
        for label in (BEFORE, AFTER):
            expect(page.get_by_text(label,exact=True).first).to_be_visible()
        page.get_by_text("放在一起比较",exact=True).first.evaluate("el => el.scrollIntoView()")
        page.wait_for_timeout(300)
        result["continue"] = snap(page,out,key,blocked,"continue")
    assert not blocked
    page.close()
    return dict(width=390,height=844,version=browser.version,outside=0,
                inputLength=len(text),expectedRemaining=int(remaining),images=result)


def run(archive, dest, enabled):
    dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest) as temp:
        root=Path(temp).resolve()
        subprocess.run(["unzip","-q",str(archive),"-d",str(root)],check=True)
        rev = json.loads((root/"zhan-local/manifest.json").read_bytes())["revision"]
        with sync_playwright() as pw, serve(root,sys.executable) as (url,key):
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium")
            try:
                result=capture(browser,url,key,dest,enabled)
            finally:
                browser.close()
        result.update(revision=rev,archive=sha256(archive.read_bytes()).hexdigest())
        (dest/"index.json").write_text(json.dumps(result,indent=2)+"\n")
        print("compared",rev,list(result["images"]))


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required.")
    os.umask(0o077)
    run(Path(sys.argv[1]),Path(sys.argv[3])/"before",False)
    run(Path(sys.argv[2]),Path(sys.argv[3])/"after",True)
