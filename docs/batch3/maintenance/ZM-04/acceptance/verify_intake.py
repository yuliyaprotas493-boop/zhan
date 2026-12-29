"""Installed kit check. Disposable isolated project only, no signing or model."""
import json
import os
from pathlib import Path
import re
import sys
import traceback
from contextlib import contextmanager, redirect_stderr
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from baseline import kit, first_run, personal, button, OLD, NEW, DETAIL, OTHER, SECRET

PICK = "从个人空间选择"
API = "/api/stage-e/personal-intake"
DRAFT = "手写草稿梧桐，请保留。"
FILES = ("roster.md", "help.txt")
PRIVATE = ("旧稿蓝松", "另一条青竹", "隐藏黄鹂", "讨论紫藤", "草稿梧桐")
LATER = "再次调整，名册改用表格展示。"


def log(*args):
    print(*args, flush=True)


def clean(raw, markers=PRIVATE):
    for marker in markers:
        assert marker.encode() not in raw and json.dumps(marker)[1:-1].encode() not in raw


def capture(p, out, name):
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    text = p.locator("body").inner_text()
    assert not re.search(r"https?://|[A-Za-z0-9_-]{40,}|/workspace/", text)
    assert not any(x in text for x in ("隐藏黄鹂","讨论紫藤","旧稿蓝松"))
    p.screenshot(path=out/(name+".png"),animations="disabled")


@contextmanager
def page_for(browser, link, revise=False):
    ctx = browser.new_context(viewport=dict(width=390, height=844),is_mobile=True,
                              has_touch=True, service_workers="block", locale="zh-CN")
    blocked, posts, reads = [], [], []
    origin = urlsplit(link).netloc
    def only_local(route):
        req = route.request
        u = urlsplit(req.url)
        if u.netloc==origin and u.scheme=="http" and "token=" not in u.query:
            if req.method in ("GET","HEAD"):
                if u.path.startswith(API):
                    reads.append("list" if u.path == API else "preview")
                return route.continue_()
            if req.method=="POST":
                if u.path=="/api/stage-e/launch" and not posts:
                    posts.append("launch")
                    return route.continue_()
                if revise and u.path.startswith("/api/stage-e/deliberations/") and u.path.endswith("/events") and posts==["launch"]:
                    posts.append("revise")
                    return route.continue_()
                if u.path.startswith(API+"/") and posts and set(req.post_data_json)=={"preview"}:
                    posts.append("issue")
                    return route.continue_()
        blocked.append(req.method)
        route.abort()
    ctx.route("**/*",only_local)
    ctx.route_web_socket("**/*",lambda ws:(blocked.append("socket"),ws.close()))
    p=ctx.new_page()
    p.set_default_timeout(45000)
    p.on("pageerror",lambda _:blocked.append("pageerror"))
    try:
        with p.expect_response("**/api/stage-e/launch") as response:
            p.goto(link,wait_until="commit")
        assert response.value.ok
        expect(button(p,"记一件事")).to_be_visible()
        assert p.evaluate("!location.hash")
        p.wait_for_timeout(500)
        assert not reads and posts==["launch"]
        yield p,reads,posts
    finally:
        ctx.close()
        log("GET 个人选择",reads,"POST",posts,"阻断或页面错误",blocked)
        assert not blocked


def choose(p, title=NEW):
    panel=p.get_by_role("dialog",name=PICK)
    with p.expect_response("**/personal-intake") as listing:
        button(p,PICK).click()
    items=listing.value.json()["items"]
    log("标题核对",[{NEW:"新稿",OTHER:"未选",LATER:"再次改写",SECRET:"隐藏"}.get(x["title"],"其他") for x in items])
    assert len(items)==2 and {x["title"] for x in items}=={title,OTHER}
    assert all(set(x) <= {"title","ref","revised","goalId"} for x in items)
    with p.expect_response("**/personal-intake/*") as preview:
        button(panel,title).click()
    raw=preview.value.body()
    clean(raw)
    item=json.loads(raw)
    assert item["text"]==title and item["revised"] and item["sources"]==item["files"]==item["limit"]==2
    assert (item["engineer"],item["reviewer"])==("fixture-engineer","fixture-reviewer")
    expect(panel.locator(".intake-text")).to_have_text(title)
    for word in ("QA名册","fixture-engineer","fixture-reviewer","2 份源码"):
        expect(panel).to_contain_text(word)
    return panel,item


def verify_project(app,b,base,desk,out):
    project=base/"QA名册"
    source=base/"source"
    source.mkdir()
    for name in FILES:
        (source/name).write_text("测试文件 "+name+"\n")
    roles=[]
    for role in ("engineer","reviewer"):
        roles.extend(["--"+role,kit.run(app,"identity","--role",role,"--home",base/role,
                      "--member","fixture-"+role,"--family","test-"+role)["public"]])
    def start(*extra):
        return kit.serve(app,project,*extra,timeout=160)
    connect=("--from-personal",desk)

    log("创建授权测试工程，尚未连接个人空间")
    with start("--source",source,*roles,"--orders","2") as link, page_for(b,link) as (p,reads,posts):
        button(p,"记一件事").click()
        expect(button(p,PICK)).to_have_count(0)
        assert not reads and posts==["launch"]
    log("明确连接，先取消和返回编辑")
    with start(*connect) as link, page_for(b,link) as (p,reads,posts):
        button(p,"记一件事").click()
        p.locator("textarea:visible").fill(DRAFT)
        panel,item=choose(p)
        assert item["remaining"]==2
        button(panel,"返回").click()
        draft=p.locator("textarea:visible")
        expect(draft).to_have_value(DRAFT)
        draft.fill("继续编辑")
        draft.fill("")
        button(p,"取消").click()
        assert posts==["launch"] and not list((project/"work/goals").glob("g-*"))
        log("返回保留草稿，可编辑，取消未下单")
        panel,item=choose(p)
        expect(panel).to_contain_text("只交办当前版本")
        expect(panel).to_contain_text("本次占用 1 张")
        assert item["remaining"]==2
        if panel.locator("summary").count():
            panel.locator("summary").first.click()
        names=all(name in panel.inner_text() for name in FILES)
        log("预览原话、两人和额度吻合，列明相对文件名",names)
        capture(p,out,"preview")
        button(panel,"重新选择").click()
        button(panel,NEW).click()
        issue=button(panel,"交办这句话")
        expect(issue).to_be_enabled()
        assert posts==["launch"] and not list((project/"work/goals").glob("g-*"))
        log("明确提交一次")
        with p.expect_response(lambda r:r.request.method=="POST" and API+"/" in r.url, timeout=120000) as sent:
            issue.click()
        assert sent.value.ok
        gid=sent.value.json()["id"]
        assert re.fullmatch("g-[a-f0-9]{10}",gid)
        expect(p.get_by_text("任务详情",exact=True)).to_be_visible(timeout=90000)
        expect(p.locator(".sheet-body")).to_contain_text(NEW,timeout=30000)
        capture(p,out,"task")
        assert posts==["launch","issue"]
        kit.wait_for(project/"work/goals"/gid/"order-1.json",90)
        log("进入任务详情，已存在第一轮工单")
    log("冷开，核对是否同一单")
    with start(*connect) as link, page_for(b,link) as (p,reads,posts):
        button(p,"记一件事").click()
        panel,item=choose(p)
        assert item["goalId"]==gid and item["remaining"]==1 and not item["changedSinceOrder"]
        expect(button(panel,"交办这句话")).to_have_count(0)
        expect(panel).to_contain_text("不会重复交办")
        capture(p,out,"reopen")
        button(panel,"查看任务").click()
        expect(p.locator(".sheet-body")).to_contain_text(NEW,timeout=30000)
        assert posts==["launch"]
    log("断开个人空间，原单保留")
    with start() as link, page_for(b,link) as (p,reads,posts):
        expect(p.locator('[data-card-id="live-ws-'+gid+'"]').first).to_be_visible(timeout=45000)
        button(p,"记一件事").click()
        expect(button(p,PICK)).to_have_count(0)
        assert not reads and posts==["launch"]
    if names:
        log("另开个人空间改写，确认原单不变")
        with first_run.serve(app,desk,"default",{}) as links, page_for(b,next(links),True) as (p,reads,posts):
            button(p,NEW).dblclick()
            expect(p.locator(".discussion")).to_contain_text(DETAIL)
            button(p,"修改想法").click()
            p.locator(".wish-editor textarea:visible").fill(LATER)
            with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/events")) as changed:
                button(p,"按新方向考虑").click()
            assert changed.value.ok and changed.value.json()["text"]==LATER
            expect(p.locator(".wish-editor")).to_have_count(0)
            expect(p.get_by_text(LATER,exact=True).first).to_be_visible()
            button(p,"返回").click()
            expect(button(p,LATER)).to_be_visible()
            log("改写已确认保存，返回后列表标题一致")
            assert posts==["launch","revise"]
        with start(*connect) as link, page_for(b,link) as (p,reads,posts):
            button(p,"记一件事").click()
            panel,item=choose(p,LATER)
            assert item["goalId"]==gid and item["remaining"]==1 and item["changedSinceOrder"]
            expect(button(panel,"交办这句话")).to_have_count(0)
            expect(panel).to_contain_text("原工单未变")
            button(panel,"查看任务").click()
            expect(p.locator(".sheet-body")).to_contain_text(NEW)
            assert posts==["launch"]
    orders=kit.run(app,"orders","--data",project)
    assert [x["goal"] for x in orders["goals"]]==[gid] and orders["limit"]==2
    checkout=kit.run(app,"checkout","--data",project,"--goal",gid,"--home",base/"engineer",
                     "--destination",base/"copy")
    assert checkout["original"]==NEW
    clean(json.dumps(checkout,ensure_ascii=False).encode())
    for f in project.rglob("*"):
        if f.is_file():
            clean(f.read_bytes(), PRIVATE+(LATER,))
    log("orders 唯一，作者领取原话逐字相等，工程未发现禁带标记")
    return names


def main(app,out):
    os.umask(0o077)
    assert __debug__ and os.nice(0)>=6
    expect.set_options(timeout=25000)
    with TemporaryDirectory() as temp, open(os.devnull,"w") as sink, redirect_stderr(sink):
        base=Path(temp)
        os.environ.update(HOME=temp,TMPDIR=temp,XDG_DATA_HOME=str(base/".local/share"))
        desk=base/".local/share/zhan/personal"
        rev=kit.run(app,"check")["revision"]
        assert re.fullmatch(r"[a-f0-9]{40}",rev)
        log("revision",rev)
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                                args=["--disable-background-networking","--no-proxy-server"])
            log("Chromium",b.version)
            with first_run.serve(app,desk,"default",{}) as links:
                personal(b,next(links))
            first_run.no_work(desk)
            names=verify_project(app,b,base,desk,out)
            b.close()
        if not names:
            log("缺少相对文件名")
            return 2
        return 0


if __name__=="__main__":
    try:
        sys.exit(main(*[Path(x).resolve(strict=True) for x in sys.argv[1:]]))
    except Exception as e:
        print(type(e).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith((".py"))][:5])
        sys.exit(1)
