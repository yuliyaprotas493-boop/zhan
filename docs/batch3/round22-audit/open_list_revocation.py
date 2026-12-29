"""Compare visible lists on the original, isolated and manually integrated kits."""
from find import connect, serve, click, expect, Path, TemporaryDirectory, shutil, os, sys, sync_playwright, sha256
with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    root=Path(tmp).resolve()
    os.environ["TMPDIR"]=str(root)
    shutil.copytree(sys.argv[1],root/"zhan-local")
    print("Manifest",sha256((root/"zhan-local/manifest.json").read_bytes()).hexdigest())
    with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        p,blocked=connect(browser,url,key,390)
        b=lambda t:p.get_by_role("button",name=t,exact=True)
        titles=("登高望远","远足看海")
        for t in titles:
            click(p,"记一件事")
            p.get_by_role("textbox").fill(t)
            click(p,"仅讨论")
            click(p,"返回")
            expect(b(t)).to_be_visible()
        s=p.get_by_role("searchbox")
        def report(label):
            print(label,[t for t in titles if b(t).is_visible()],"search field",s.is_visible())
        report("Initially")
        if s.is_visible():
            s.fill("登高")
            expect(b(titles[1])).to_be_hidden()
        report("Before revocation")
        (root/"demo/work/DELIBERATIONS_REVOKED").touch(exist_ok=False)
        p.wait_for_timeout(6500)
        report("Revoked 6.5s")
        if s.is_visible() and s.is_enabled():
            s.fill("看海")
            p.wait_for_timeout(500)
            report("Change search after revocation")
        click(p,"打开快捷轮盘")
        click(p,"任务")
        p.wait_for_timeout(1500)
        report("Switch page after revocation")
        assert not blocked
        browser.close()
