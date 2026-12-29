"""Duplicate-title correction. Only one project may be created."""
import sys, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import try_shelf as qa
from try_shelf import TITLE, log, button, expect


def walk(browser, app, out, base, src, ids):
    root = base / ".local/share/zhan/personal"
    expect.set_options(timeout=45000)
    for retry in (False, True):
        with qa.session(browser, app, root, 390, src, ids) as page:
            page.set_default_timeout(30000)
            button(page, "工程项目").tap()
            button(page, "新建工程").tap()
            title = page.locator("input[type=text]")
            title.fill(TITLE)
            page.locator("input[type=number]").fill("2")
            files = page.locator("input[type=file]")
            files.nth(1).set_input_files(src)
            files.nth(2).set_input_files(ids["engineer"])
            files.nth(3).set_input_files(ids["reviewer"])
            preview = button(page, "核对授权范围")
            preview.tap()
            create = button(page, "授权并新建工程")
            if not retry:
                expect(create).to_be_visible()
                try:
                    create.tap()
                except Exception as exc:
                    log("导航", type(exc).__name__)
                expect(button(page, "从个人空间选择")).to_be_visible(timeout=65000)
                log("首次创建，未交办")
                continue
            body = page.locator("body")
            expect(body).to_contain_text("工程名已登记")
            assert title.input_value()==TITLE and files.evaluate_all("a=>a.map(e=>e.files.length)")==[0,2,1,1]
            log("发现重名，原名称、目录两文件、双方公开身份仍在")
            qa.TITLE = TITLE + "二"
            title.fill(qa.TITLE)
            preview.tap()
            expect(create).to_be_visible()
            for key in [qa.TITLE, "guide/help.txt", "剩余 2 张", "fixture-engineer", "fixture-reviewer"]:
                expect(body).to_contain_text(key)
            log("只改名，预览显示新名称、子目录、原上限及双方身份")
            button(page, "取消").tap()
            expect(button(page, TITLE)).to_be_visible()
            expect(button(page, qa.TITLE)).to_have_count(0)
    config, = base.rglob("project.json")
    orders = qa.kit.run(app, "orders", "--data", config.parent)
    assert orders["limit"] == 2 and not orders["goals"]
    log("取消后仅原工程，未派工，额度 2")


if __name__=="__main__":
    try:
        qa.walk = walk
        qa.main(Path(sys.argv[1]).resolve(strict=True), None)
    except Exception as exc:
        log(type(exc).__name__, [(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(exc.__traceback__)][:5])
        sys.exit(1)
