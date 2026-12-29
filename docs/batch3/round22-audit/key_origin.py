"""Open the same drawer from different controls, without authorization or tasks."""
from find import TemporaryDirectory,Path,shutil,os,sys,connect,serve,sync_playwright,expect,urlsplit


def check(browser,url):
    p=browser.new_page(viewport={"width":1366,"height":844})
    p.set_default_timeout(4500)
    unexpected=[]
    def local(route):
        req=route.request
        if req.method=="GET" and urlsplit(req.url).netloc==urlsplit(url).netloc:return route.continue_()
        unexpected.append(req.method)
        route.abort()
    p.route("**/*",local)
    p.goto(url)
    button=lambda name:p.get_by_role("button",name=name,exact=True)
    menu=button("菜单与对话")
    connect_button=button("连接本机工作台")
    drawer=p.get_by_role("complementary",name="工具抽屉")
    if not connect_button.is_visible():
        button("打开快捷轮盘").click()
        button("裁决").click()
    expect(connect_button).to_be_visible()
    for source in (menu,connect_button,menu):
        source.focus()
        p.keyboard.press("Enter")
        expect(drawer).to_be_visible()
        p.get_by_placeholder("输入连接密钥").focus()
        p.keyboard.press("Escape")
        expect(drawer).not_to_be_visible()
        expect(connect_button).to_be_visible()
        p.wait_for_timeout(350)
        active=p.locator(":focus").and_(menu).count()
        print("Origin", "menu" if source is menu else "connect","menu focused",active)
        if source is menu:expect(menu).to_be_focused()
        else:expect(menu).not_to_be_focused()
    assert not unexpected
    print("Other opener respected. No writes or external requests.")
    p.close()


if __name__=="__main__":
    assert __debug__
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root=Path(tmp).resolve()
        os.environ["TMPDIR"]=str(root)
        shutil.copytree(sys.argv[1],root/"zhan-local")
        with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
            check(browser,url)
            browser.close()
