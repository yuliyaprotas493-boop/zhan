"""Exercise post-revocation typing even with the previously focused field removed."""
from find import connect,serve,click,expect,Path,TemporaryDirectory,shutil,os,sys,sync_playwright
from urllib.parse import unquote

with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    root=Path(tmp).resolve()
    os.environ["TMPDIR"]=str(root)
    shutil.copytree(sys.argv[1],root/"zhan-local")
    with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        p,blocked=connect(browser,url,key,390)
        titles=("登高望远","远足看海")
        b=lambda t:p.get_by_role("button",name=t,exact=True)
        for t in titles:
            click(p,"记一件事")
            p.get_by_role("textbox").fill(t)
            click(p,"仅讨论")
            click(p,"返回")
            expect(b(t)).to_be_visible()
        writes=[]
        requests=[]
        p.on("request",lambda r:requests.append(unquote(r.url)) if r.method=="GET" else writes.append(r.method))
        field=p.get_by_role("searchbox")
        field.fill("登高")
        expect(b(titles[0])).to_be_visible()
        expect(b(titles[1])).not_to_be_visible()
        expect(field).to_be_focused()
        (root/"demo/work/DELIBERATIONS_REVOKED").touch(exist_ok=False)
        p.wait_for_timeout(6500)
        print("Revoked at 6.5 s",field.is_visible(),[t for t in titles if b(t).is_visible()])
        for key in ("Backspace","Backspace"):
            p.keyboard.press(key)
        p.keyboard.insert_text("看海")
        p.wait_for_timeout(900)
        print("Typed 看海",field.is_visible(),[t for t in titles if b(t).is_visible()])
        assert not field.is_visible() and not any(t in p.locator("body").inner_text() for t in titles)
        assert not (writes or blocked) and not any("登高" in u or "看海" in u for u in requests)
        print("No cached title or new query after post-revocation typing")
        browser.close()
