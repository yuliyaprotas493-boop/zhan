"""Keyboard supplement, no external actions or customer data."""
from find import Path,TemporaryDirectory,shutil,os,sys,sync_playwright,serve,connect,expect,urlsplit


def check(p):
    calls=[]
    p.on("request",lambda r:calls.append((r.method,urlsplit(r.url).path)) if r.method!="GET" else None)
    b=lambda t:p.get_by_role("button",name=t,exact=True)
    menu=b("菜单与对话")
    panel=p.get_by_role("complementary",name="工具抽屉")
    for _ in range(16):
        if p.locator(":focus").and_(menu).count():break
        p.keyboard.press("Tab")
    expect(menu).to_be_focused()
    for i in (1,2):
        p.keyboard.press("Enter")
        expect(panel).to_be_visible()
        p.wait_for_timeout(400)
        p.keyboard.press("Tab")
        p.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        expect(menu).to_be_focused()
        p.wait_for_timeout(500)
        expect(menu).to_be_focused()
        print("Menu focus restored after moving inside",i)
    b("记一件事").click()
    p.get_by_role("textbox").fill("周末再读")
    p.keyboard.press("Escape")
    expect(p.get_by_role("heading",name="任务",exact=True)).to_be_visible()
    p.wait_for_timeout(400)
    expect(menu).not_to_be_focused()
    assert not calls
    print("Unrelated Escape did not target menu, no writes")


if __name__=="__main__":
    assert __debug__
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root=Path(tmp).resolve()
        os.environ["TMPDIR"]=str(root)
        shutil.copytree(sys.argv[1],root/"zhan-local")
        with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
            width=int(sys.argv[2])
            print("Chromium",browser.version,"viewport",width,844)
            p,blocked=connect(browser,url,key,width)
            check(p)
            assert not blocked
            browser.close()
