"""One local app, two disposable homes, sequential anonymous data only."""
import os, sys, json, traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0,str(Path(__file__).parent.resolve()))
from try_shelf import kit,button,session,first_run,fixtures,record,IDEA,TITLE,log


def test(app,tmp,b):
    base=Path(tmp)
    a,bhome=base/"a",base/"b"
    a.mkdir()
    bhome.mkdir()
    src,ids=fixtures(app,base)
    profile=Path(".local/share/zhan/personal")
    with session(b,app,a/profile,390,src,ids) as p:
        record(p)
        button(p,"返回").tap()
        button(p,"工程项目").tap()
        button(p,"新建工程").tap()
        p.locator("input[type=text]").fill(TITLE)
        p.locator("input[type=number]").fill("2")
        files=p.locator("input[type=file]")
        files.nth(1).set_input_files(src)
        files.nth(2).set_input_files(ids["engineer"])
        files.nth(3).set_input_files(ids["reviewer"])
        button(p,"核对授权范围").tap()
        create=button(p,"授权并新建工程")
        expect(create).to_be_visible()
        body=p.locator("body").inner_text()
        assert all(json.loads(x.read_bytes())["public_key"] in body for x in ids.values())
        assert "guide/help.txt" in body
        try:
            create.tap()
        except Exception as e:
            log("导航时触控调用",type(e).__name__)
        expect(button(p,"从个人空间选择")).to_be_visible(timeout=60000)
        assert p.evaluate("!location.hash") and IDEA not in p.locator("body").inner_text()
        log("A 创建完成，工程未自动读取讨论")
    config,=a.rglob("project.json")
    project=config.parent
    assert (project/"samples/guide/help.txt").read_bytes()==(src/"guide/help.txt").read_bytes()
    first_run.no_work(a/profile)
    with session(b,app,bhome/profile,1280,src,ids) as p:
        expect(button(p,"说说我的想法")).to_be_visible()
        assert IDEA not in p.locator("body").inner_text()
        with p.expect_response("**/project-shelf") as resp:
            button(p,"工程项目").click()
        assert resp.value.json()==dict(items=[],blocked=0)
        expect(p.locator("body")).to_contain_text("还没有工程项目")
        assert TITLE not in p.locator("body").inner_text()
        log("B 无个人原话，清单为空，blocked=0")
    assert not list(bhome.rglob("project.json"))
    with session(b,app,a/profile,1280,src,ids) as p:
        expect(button(p,IDEA)).to_be_visible()
        with p.expect_response("**/project-shelf") as resp:
            button(p,"工程项目").click()
        item,=resp.value.json()["items"]
        assert (item["title"],item["sources"],item["orders"])==(TITLE,2,2)
        button(p,TITLE).click()
        expect(button(p,"确认打开工程")).to_be_visible()
        expect(p.locator("body")).to_contain_text("剩余 2 张")
        button(p,"取消").click()
        expect(button(p,TITLE)).to_be_visible()
        log("A 冷开仍有一工程，预览后取消，额度 2/2")
    result=kit.run(app,"orders","--data",project)
    assert result["limit"]==2 and not result["goals"]
    log("A orders limit=2 goals=0")


if __name__=="__main__":
    try:
        assert __debug__ and os.nice(0)>=9
        os.umask(0o077)
        expect.set_options(timeout=30000)
        with TemporaryDirectory() as tmp,sync_playwright() as pw:
            os.environ.update(HOME=tmp,XDG_DATA_HOME=tmp+"/.local/share",TMPDIR=tmp)
            b=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                                args=["--disable-background-networking","--no-proxy-server"])
            test(Path(sys.argv[1]).resolve(),tmp,b)
            b.close()
    except Exception as exc:
        log(type(exc).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(exc.__traceback__)][:5])
        sys.exit(1)
