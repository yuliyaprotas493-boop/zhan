"""Independent supplement to the original blind5 test, local clean fixtures only."""
import sys, os, tempfile, shutil
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'blind5'))
from check import serve, connect, expect, sync_playwright

def caret(field, prefix):
    expected = len(prefix.encode("utf-16-le")) // 2
    position = field.evaluate('e=>[document.activeElement===e,e.selectionStart,e.selectionEnd]')
    assert position == [True, expected, expected],position
    return expected

def run(browser, kit, width):
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        folder=Path(tmp)
        os.environ["TMPDIR"]=os.environ["HOME"]=tmp
        shutil.copytree(kit,folder/"zhan-local")
        with serve(folder,sys.executable) as (url,key):
            page,blocked=connect(browser,url,key,width)
            writes=[]
            page.on("request",lambda r:writes.append((r.method,urlsplit(r.url).path)) if r.method not in ("GET","HEAD","OPTIONS") else None)
            button=lambda s:page.get_by_role("button", name=s,exact=True)
            original="陪外婆过生日🙂\n准备鲜花🌼"
            button("说说我的想法").click()
            page.get_by_role("textbox").fill(original)
            with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/deliberations")) as response:
                button("仅讨论").click()
            assert response.value.status==200 and response.value.json()["original"]==original
            field=page.get_by_role("dialog").get_by_role("textbox")
            for suffix in (" 10:30"," 12:00"):
                button("修改想法").tap()
                expect(field).to_have_value(original)
                initial=caret(field,original)
                page.keyboard.type(suffix,delay=55)
                expect(field).to_have_value(original+suffix)
                caret(field,original+suffix)
                page.keyboard.press("ArrowLeft")
                page.keyboard.press("ArrowLeft")
                left=original+suffix[:-2]
                caret(field,left)
                for piece in ("A","🙂","B"):
                    page.keyboard.insert_text(piece)
                    left+=piece
                    page.wait_for_timeout(400)
                    expect(field).to_have_value(left+suffix[-2:])
                    caret(field,left)
                page.wait_for_timeout(1500)
                caret(field,left)
                button("取消").tap()
                expect(field).not_to_be_visible()
                assert writes==[("POST","/api/stage-e/deliberations")] and not blocked
                print(width,repr(original),initial,repr(left+suffix[-2:]),"cancel",writes,"blocked",blocked)
            page.close()

if __name__=="__main__":
    assert __debug__
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--no-proxy-server"])
        print(browser.version)
        for width in (320,390):run(browser,Path(sys.argv[1]).resolve(),width)
        browser.close()
