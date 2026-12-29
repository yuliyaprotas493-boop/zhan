"""ZM-04 old-kit experiment only. Disposable people, source and isolated HOME."""
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
import json
import os
import re
import sys
from playwright.sync_api import sync_playwright, expect

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[4]/"scripts"), str(HERE.parents[1]/"ZM-03/acceptance")]
import test_zhan_project_kit as kit
import first_run

OLD = "旧稿蓝松：把名册标题改成花名册。"
NEW = "新稿海棠：请给名册帮助页加上按姓名查找的说明。"
OTHER = "另一条青竹：周末练习画画。"
HIDDEN_WISH = "隐藏黄鹂：下个月学做面包。"
DETAIL = "讨论紫藤：这一条不能跟到工单。"
MARKERS = ("旧稿蓝松", "新稿海棠", "另一条青竹", "隐藏黄鹂", "讨论紫藤")


def button(page, text):
    return page.get_by_role("button", name=text, exact=True)


def personal(browser, link):
    ctx = browser.new_context(viewport=dict(width=390, height=844), service_workers="block")
    writes = ["launch", "deliberations", "deliberations", "deliberations", "events", "events"]
    seen, blocked = [], []
    def guard(route):
        r = route.request
        u = urlsplit(r.url)
        op = u.path.split("/")[-1]
        if u.netloc == urlsplit(link).netloc and u.scheme == "http" and not u.query:
            if r.method in ("GET", "HEAD"):
                return route.continue_()
            if r.method == "POST" and writes[len(seen):][:1] == [op]:
                seen.append(op)
                return route.continue_()
        blocked.append(True)
        route.abort()
    ctx.route("**/*", guard)
    ctx.route_web_socket("**/*", lambda ws: (blocked.append(True),ws.close()))
    p = ctx.new_page()
    p.set_default_timeout(30000)
    try:
        p.goto(link)
        for text in (OTHER, HIDDEN_WISH, OLD):
            button(p, "记一件事").click()
            p.locator("textarea:visible").fill(text)
            if text == HIDDEN_WISH:
                p.get_by_role("checkbox",name=re.compile("隐藏列表预览")).check()
            button(p,"仅讨论").click()
            expect(p.locator(".discussion")).to_contain_text(text, timeout=20000)
            if text == HIDDEN_WISH:
                expect(button(p,"恢复列表预览")).to_be_enabled()
            if text == OLD:
                for start, value, save in (("修改想法",NEW,"按新方向考虑"),("添加做法",DETAIL,"加入比较")):
                    button(p,start).click()
                    p.locator(".wish-editor textarea:visible").fill(value)
                    button(p,save).click()
                    expect(p.locator(".discussion")).to_contain_text(value, timeout=20000)
            button(p,"返回").click()
        expect(button(p,"记一件事")).to_be_visible()
        expect(p.locator("body")).to_contain_text("新稿海棠",timeout=15000)
        screen = p.locator("body").inner_text()
        assert "另一条青竹" in screen and "隐藏黄鹂" not in screen
        assert seen == writes and not blocked
        print("个人空间：3 条，2 条可见，1 条隐藏。目标已改写，另存一条做法。POST", seen, flush=True)
    finally:
        ctx.close()


def observe(p, step):
    text = p.locator("body").inner_text()
    assert not any(m in text for m in MARKERS)
    assert not re.search(r"https?://|[A-Za-z0-9_-]{26,}", text)
    labels = p.get_by_role("button").evaluate_all("es=>es.map(b=>b.getAttribute('aria-label')||b.innerText)")
    assert not re.search(r"https?://|[A-Za-z0-9_-]{26,}", str(labels))
    print(step, text.replace("\n"," "), "按钮", labels, flush=True)


def main(app):
    os.umask(0o077)
    assert os.sched_getaffinity(0)=={0} and os.nice(0)>=16
    with TemporaryDirectory() as temp:
        base = Path(temp)
        os.environ.update(HOME=temp, XDG_DATA_HOME=str(base/".local/share"),TMPDIR=temp)
        rev=kit.run(app,"check")["revision"]
        assert rev=="252a92fec74fc50783fcce98b302f13dd30f719f"
        print("revision",rev,flush=True)
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                                   args=["--disable-background-networking","--no-proxy-server"])
            print("Chromium",b.version,flush=True)
            root = base/".local/share/zhan/personal"
            with first_run.serve(app,root,"default",{}) as links:
                personal(b,next(links))
            first_run.no_work(root)
            auth={}
            for role in ("engineer","reviewer"):
                auth[role]=kit.run(app,"identity","--role",role,"--member","fixture-"+role,
                                   "--family","test-"+role,"--home",base/role)["public"]
                print("可弃测试角色",role,flush=True)
            source=base/"source"
            source.mkdir()
            (source/"roster.md").write_text("名册\n")
            (source/"help.txt").write_text("帮助\n")
            data=base/"project"
            with open(os.devnull,"w") as sink, redirect_stderr(sink):
                with kit.serve(app,data,"--source",source,"--engineer",auth["engineer"],
                               "--reviewer",auth["reviewer"],"--orders","2",timeout=120) as link:
                    with kit.connected(b,link,390) as (p,posts):
                        p.wait_for_timeout(1000)
                        observe(p,"工程首页")
                        button(p,"说说我的想法").click()
                        field=p.locator("textarea:visible")
                        expect(field).to_have_value("")
                        observe(p,"提交前")
                        assert button(p,"交给绽").is_disabled()
                        button(p,"取消").click()
                        button(p,"菜单与对话").click()
                        observe(p,"工程菜单")
                        search=p.get_by_role("searchbox",name="搜索工作台")
                        search.fill("新稿")
                        expect(p.locator("body")).to_contain_text("无匹配项",timeout=16000)
                        observe(p,"工程搜索")
                        assert posts==["launch"]
                        print("工程 POST",posts,flush=True)
            b.close()
        orders=kit.run(app,"orders","--data",data)
        assert orders["goals"]==[] and orders["limit"]==2
        print("工程额度 2，工单 0。",flush=True)


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]).resolve(strict=True))
    except Exception as exc:
        import traceback
        print(type(exc).__name__, [x.lineno for x in traceback.extract_tb(exc.__traceback__) if x.filename==__file__])
        sys.exit(1)
