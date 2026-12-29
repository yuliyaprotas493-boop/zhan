"""Read-only personal-space exploration plus one local note. No engineering permissions."""
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

sys.path.insert(0,str(Path(__file__).resolve().parent))
from first_run import serve, no_work

IDEA = "请给软件增加深色模式，晚上打开不刺眼。"
def visit(browser, handoffs, folder, cold):
    context = browser.new_context(viewport=dict(width=390,height=844),is_mobile=True,has_touch=True,service_workers="block")
    link=next(handoffs)
    origin=urlsplit(link).netloc
    writes=["/api/stage-e/launch"]+([] if cold else ["/api/stage-e/deliberations"])
    seen=[]
    blocked=[]
    def guard(route):
        req=route.request
        u=urlsplit(req.url)
        if u.scheme=="http" and u.netloc==origin and "token=" not in u.query:
            if req.method in ("GET","HEAD"):
                return route.continue_()
            if req.method=="POST" and writes[len(seen):][:1]==[u.path]:
                seen.append(u.path)
                print("POST", u.path,flush=True)
                return route.continue_()
        blocked.append(req.method)
        route.abort()
    context.route("**/*",guard)
    context.route_web_socket("**/*",lambda ws: (blocked.append("WS"),ws.close()))
    page=context.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror",lambda _:blocked.append("pageerror"))
    with page.expect_response("**/api/stage-e/launch") as response:
        page.goto(link)
    assert response.value.ok and page.evaluate("!location.hash")
    def button(label):
        return page.get_by_role("button",name=label,exact=True)
    expect(button("记一件事")).to_be_visible(timeout=15000)
    page.wait_for_timeout(1000)
    while True:
        page.wait_for_timeout(450)
        text=page.locator("body").inner_text()
        assert not re.search(r"https?://|[A-Za-z0-9_-]{27,}",text)
        print("页面",text[:1100],flush=True)
        line=input("指令 ").strip()
        try:
            for cmd in line.split(","):
                if cmd=="stop":
                    context.close()
                    print("阻断",blocked,flush=True)
                    assert not blocked and seen==writes
                    return
                if cmd=="fill":
                    page.locator("textarea:visible").fill(IDEA)
                elif cmd.startswith("snap"):
                    assert re.fullmatch("snap[0-9]+",cmd)
                    page.screenshot(path=folder/(cmd+".png"),animations="disabled")
                elif cmd=="esc":
                    page.keyboard.press("Escape")
                elif cmd=="buttons":
                    print(page.get_by_role("button").evaluate_all("es=>es.map(b=>b.getAttribute('aria-label') || b.textContent.slice(0,20))"))
                elif cmd:
                    button(cmd).click()
                page.wait_for_timeout(350)
        except Exception as e:
            print(type(e).__name__,flush=True)

def main():
    os.umask(0o077)
    with TemporaryDirectory() as d, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                                   args=["--disable-background-networking","--no-proxy-server"])
        root=Path(d)/"new"
        for cold in (False,True):
            with serve(Path(sys.argv[1]),root,"--link",{}) as links:
                visit(browser,links,Path(sys.argv[2]),cold)
            no_work(root)
        browser.close()
if __name__=="__main__":
    try:
        main()
    except Exception as e:
        sys.exit(type(e).__name__)
