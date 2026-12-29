"""Slow touch and keyboard regression, then separate read-back after a fixture order."""
import sys, os, traceback, re
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stderr
from playwright.sync_api import expect, sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parent))
from touch import ONE,TWO,HIDDEN,row,note,visit,shot,times,first_run,kit,button
from verify_intake import page_for,choose,NEW


def check_list(p):
    expect(row(p,HIDDEN)).to_be_visible()
    assert HIDDEN not in p.locator("body").inner_text()
    assert HIDDEN not in p.locator("body").aria_snapshot()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")


def detail(p,text):
    expect(p.locator(".discussion h3").first).to_have_text(text)
    expect(p.locator(".discussion")).to_contain_text("请到对应的工程查看原单")
    display=p.locator(".discussion").inner_text()
    assert "未派工" not in display and "未发送到工程项目" not in display
    assert "尚未执行" not in p.locator(".sheet-bar").inner_text()


def taps(p,width,out):
    for n,text in enumerate((ONE,TWO,HIDDEN),1):
        check_list(p)
        title=row(p,text)
        title.tap()
        expect(title).to_have_attribute("aria-expanded","true")
        read=button(p,"查看讨论")
        expect(read).to_have_count(1)
        expect(read).to_be_visible()
        p.wait_for_timeout(730)
        check_list(p)
        in_view=read.evaluate("""b=>{const r=b.getBoundingClientRect()
            return b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}""")
        if not in_view:
            read.scroll_into_view_if_needed()
        if n==1 or n==3:
            shot(p,out,f"expanded-{width}-{n}")
        read.tap()
        a,b=times(p)
        assert b[0]-a[0]>500 and a[1]==b[1]=="touch"
        detail(p,text)
        print(width,n,"touch ms",round(b[0]-a[0],1),"可直接看到按钮中心",in_view,"打开正确",flush=True)
        button(p,"返回").tap()
        check_list(p)
    # Verify the unmodified gestures too, after all read-only checks.
    target=row(p,ONE)
    target.tap()
    expect(target).to_have_attribute("aria-expanded","true")
    p.wait_for_timeout(640)
    target.tap()
    expect(target).to_have_attribute("aria-expanded","false")
    p.wait_for_timeout(400)
    target.dblclick()
    detail(p,ONE)
    a,b=times(p)
    print(width,"单击可收起，鼠标双击间隔 ms",round(b[0]-a[0],1),flush=True)
    button(p,"返回").tap()


def tab_to(p,locator):
    for _ in range(32):
        if locator.evaluate("b=>b===document.activeElement"):
            return
        p.keyboard.press("Tab")
    raise AssertionError("keyboard focus")


def keys(p,out):
    check_list(p)
    for n,(text,key) in enumerate(((ONE,"Enter"),(TWO,"Space")),1):
        item=row(p,text)
        tab_to(p,item)
        p.keyboard.press(key)
        detail(p,text)
        if n==1:
            shot(p,out,"keyboard")
        tab_to(p,button(p,"返回"))
        p.keyboard.press("Enter")
        check_list(p)
        print(1280,n,key,"详情正确，键盘返回，焦点回标题",item.evaluate("b=>b===document.activeElement"),flush=True)


def gestures(app,b,root,out):
    for width in (390,320,1280):
        print("开始",width,flush=True)
        with first_run.serve(app,root,"default",{}) as links, visit(b,next(links),width,3 if width==390 else 0) as p:
            if width==390:
                for text in (ONE,TWO,HIDDEN):
                    note(p,text)
            (taps(p,width,out) if width<800 else keys(p,out))
        first_run.no_work(root)


def ordered(app,b,root,out):
    base=root.parents[3]
    with first_run.serve(app,root,"default",{}) as links,visit(b,next(links),390,2) as p:
        note(p,TWO)
        note(p,ONE)
    args=[]
    for role in ("engineer","reviewer"):
        args.extend(["--"+role,kit.run(app,"identity","--role",role,"--home",base/role,
                     "--member","fixture-"+role,"--family","test-"+role)["public"]])
    src=base/"source"
    src.mkdir()
    (src/"notes.md").write_text("记事本\n")
    project=base/"QA"
    with kit.serve(app,project,"--source",src,*args,"--orders","1","--from-personal",root,timeout=120) as link:
        with page_for(b,link) as (p,reads,posts):
            button(p,"从个人空间选择").click()
            button(p,TWO).click()
            panel=p.get_by_role("dialog",name="从个人空间选择")
            expect(panel.locator(".intake-text")).to_have_text(TWO)
            with p.expect_response(lambda r:r.request.method=="POST" and "personal-intake/" in r.url) as sent:
                button(panel,"交办这句话").click()
            assert sent.value.ok
            gid=sent.value.json()["id"]
            assert re.fullmatch("g-[0-9a-f]{10}",gid)
            expect(p.locator(".sheet-body")).to_contain_text(TWO)
            kit.wait_for(project/"work/goals"/gid/"order-1.json",90)
            assert posts==["launch","issue"]
            shot(p,out,"project")
    def count():
        assert [o["goal"] for o in kit.run(app,"orders","--data",project)["goals"]]==[gid]
    count()
    with first_run.serve(app,root,"default",{}) as links,visit(b,next(links),390,0) as p:
        row(p,TWO).tap()
        expect(button(p,"查看讨论")).to_be_visible()
        p.wait_for_timeout(650)
        button(p,"查看讨论").tap()
        detail(p,TWO)
        print("已交办后个人页",p.locator(".discussion p").first.inner_text(),flush=True)
        shot(p,out,"ordered")
        button(p,"返回").tap()
        expect(row(p,ONE)).to_be_visible()
        assert "尚未执行" not in p.locator("body").inner_text()
    first_run.no_work(root)
    count()
    print("个人页只读，工程仍为同一张工单。",flush=True)


def main(app,out,mode):
    assert __debug__ and os.nice(0)>=8
    os.umask(0o077)
    expect.set_options(timeout=16000)
    with TemporaryDirectory() as tmp,open(os.devnull,"w") as sink,redirect_stderr(sink),sync_playwright() as pw:
        os.environ.update(HOME=tmp,XDG_DATA_HOME=tmp+"/.local/share",TMPDIR=tmp)
        root=Path(tmp)/".local/share/zhan/personal"
        rev=kit.run(app,"check")["revision"]
        assert re.fullmatch("[0-9a-f]{40}",rev)
        print(rev,flush=True)
        b=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                             args=["--disable-background-networking","--no-proxy-server"])
        print("Chromium",b.version,flush=True)
        {"gestures":gestures,"ordered":ordered}[mode](app,b,root,out)
        b.close()


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]).resolve(strict=True),sys.argv[3])
    except Exception as e:
        print(type(e).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(e.__traceback__)][:5])
        sys.exit(1)
