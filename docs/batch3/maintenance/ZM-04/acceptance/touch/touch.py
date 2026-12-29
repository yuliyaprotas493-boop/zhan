"""Anonymous personal-space slow taps. Never read the owner file or print a link."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from urllib.parse import urlsplit
import os, re, sys, traceback
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from baseline import first_run, kit, button

ONE = "周末去公园画一棵树"
TWO = "给记事本加大字号"
HIDDEN = "隐藏示例雨天散步"


@contextmanager
def visit(browser, link, width, count):
    ctx=browser.new_context(viewport=dict(width=width,height=600 if width==320 else 844),
                            has_touch=width<800,is_mobile=width<800,service_workers="block")
    origin=urlsplit(link).netloc
    posts,blocked=[],[]
    allowed=["/api/stage-e/launch"]+["/api/stage-e/deliberations"]*count
    def guard(route):
        r=route.request
        u=urlsplit(r.url)
        if u.scheme=="http" and u.netloc==origin and "token=" not in u.query:
            if r.method in ("GET","HEAD"):
                return route.continue_()
            if r.method=="POST" and allowed[len(posts):][:1]==[u.path]:
                posts.append(u.path)
                return route.continue_()
        blocked.append(r.method)
        route.abort()
    ctx.route("**/*",guard)
    ctx.route_web_socket("**/*",lambda ws:(blocked.append("WS"),ws.close()))
    p=ctx.new_page()
    p.set_default_timeout(30000)
    p.on("pageerror",lambda _:blocked.append("error"))
    try:
        with p.expect_response("**/api/stage-e/launch") as connected:
            p.goto(link)
        assert connected.value.ok
        expect(button(p,"记一件事")).to_be_visible()
        assert p.evaluate("!location.hash")
        p.evaluate("""() => {
            window.qaEvents = [];
            document.addEventListener("click", e => {
              if(e.isTrusted) window.qaEvents.push([performance.now(), e.pointerType, e.detail]);
            }, true);
        }""")
        yield p
        assert posts==allowed
    finally:
        ctx.close()
        print("POST", [x.split("/")[-1] for x in posts], "阻断或页面错误",blocked,flush=True)
        assert not blocked


def note(p,text):
    button(p,"记一件事").tap()
    p.locator("textarea:visible").fill(text)
    if text==HIDDEN:
        p.get_by_role("checkbox",name=re.compile("隐藏列表预览")).check()
    with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/deliberations")) as res:
        button(p,"仅讨论").tap()
    assert res.value.ok and res.value.json()["actionAllowed"] is False
    expect(p.locator(".discussion h3").first).to_have_text(text)
    button(p,"返回").tap()
    expect(row(p,text)).to_be_visible()


def row(p,text):
    return p.get_by_role("button",name=re.compile("^"+("已隐藏的想法" if text==HIDDEN else text)))


def shot(p,out,name):
    text=p.locator("body").inner_text()
    assert HIDDEN not in text and not re.search(r"https?://|[A-Za-z0-9_-]{32,}",text)
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    p.screenshot(path=out/(name+".png"),animations="disabled")


def times(p):
    return p.evaluate("window.qaEvents.slice(-2)")


def slow(p,text,out):
    target=row(p,text)
    count=p.get_by_role("button").count()
    target.tap()
    expect(target).to_have_attribute("aria-expanded","true")
    p.wait_for_timeout(720)
    expect(p.locator(".discussion")).to_have_count(0)
    assert p.get_by_role("button").count()==count
    expanded=target.inner_text().replace("\n"," ")
    shot(p,out,"expanded")
    target.tap()
    expect(target).to_have_attribute("aria-expanded","false")
    expect(p.locator(".discussion")).to_have_count(0)
    a,b=times(p)
    assert b[0]-a[0]>500 and a[1]==b[1]=="touch"
    print("展开文案",expanded,"按钮数不变",count,"两次触控间隔 ms",round(b[0]-a[0],1),"第二次收起",flush=True)
    target.dblclick()
    expect(p.locator(".discussion h3").first).to_have_text(text)
    a,b=times(p)
    print("双击进入",text,"间隔 ms",round(b[0]-a[0],1),flush=True)
    button(p,"返回").tap()
    expect(row(p,TWO)).to_be_visible()


def main(app,out):
    assert __debug__ and os.nice(0)>=8
    os.umask(0o077)
    expect.set_options(timeout=18000)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        os.environ.update(HOME=tmp,XDG_DATA_HOME=tmp+"/.local/share",TMPDIR=tmp)
        root=Path(tmp)/".local/share/zhan/personal"
        rev=kit.run(app,"check")["revision"]
        assert re.fullmatch("[0-9a-f]{40}",rev)
        print(rev,flush=True)
        b=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                             args=["--disable-background-networking","--no-proxy-server"])
        print("Chromium",b.version,flush=True)
        with first_run.serve(app,root,"default",{}) as links, visit(b,next(links),390,2) as p:
            note(p,ONE)
            note(p,TWO)
            slow(p,ONE,out)
        first_run.no_work(root)
        b.close()


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]).resolve(strict=True))
    except Exception as e:
        print(type(e).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(e.__traceback__)][:4])
        sys.exit(1)
