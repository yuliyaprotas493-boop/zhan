"""Interactive confirmation of in-place corrections and discussion return."""
import json, os, sys, re, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import try_shelf as qa
from try_shelf import IDEA, OTHER, TITLE, log, button, expect, safe


def walk(browser, app, out, base, src, ids):
    root = base / ".local/share/zhan/personal"
    for width in (390, 1280):
        with qa.session(browser, app, root, width, src, ids) as page:
            body = page.locator("body")
            files = page.locator("input[type=file]")
            title = page.locator("input[type=text]")
            count = page.locator("input[type=number]")
            while True:
                try:
                    page.wait_for_timeout(800)
                    log("页面", safe(body.inner_text().replace("\n"," "))[:840],
                        "横溢", page.evaluate("document.documentElement.scrollWidth-innerWidth"))
                except Exception:
                    log("切换中")
                line = input().strip()
                log("操作",safe(line))
                if line in ("cold", "stop"):
                    break
                try:
                    for cmd in line.split(","):
                        if cmd in ("idea", "other"):
                            qa.record(page, IDEA if cmd=="idea" else OTHER)
                        elif cmd=="name":
                            title.fill(TITLE)
                        elif cmd=="two":
                            count.fill("2")
                        elif cmd=="show":
                            log(safe(str(page.get_by_role("button").evaluate_all(
                                "es=>es.map(e=>[e.getAttribute('aria-label')||e.innerText,e.disabled])"))))
                        elif cmd=="check":
                            log("表单",title.input_value()==TITLE,count.input_value()=="2",
                                files.evaluate_all("es=>es.map(e=>e.files.length)"))
                        elif cmd=="keys":
                            assert all(json.loads(x.read_bytes())["public_key"] in body.inner_text() for x in ids.values())
                            log("公钥均相符")
                        elif cmd=="help":
                            page.locator(".discussion summary").first.tap()
                        elif cmd in ("dir","pair","author","wrong","reviewer"):
                            i, selection = {"dir":(1,src),"pair":(0,[src/"roster.md",src/"guide/help.txt"]),
                                            "author":(2,ids["engineer"]),"wrong":(3,ids["engineer"]),
                                            "reviewer":(3,ids["reviewer"])}[cmd]
                            files.nth(i).set_input_files(selection)
                        elif cmd=="narrow":
                            page.set_viewport_size(dict(width=320,height=600))
                        elif cmd=="focus":
                            log(safe(page.evaluate("document.activeElement.getAttribute('aria-label')||document.activeElement.innerText")[:50]))
                        elif cmd in ("Tab","Enter","Escape"):
                            page.keyboard.press(cmd)
                        elif re.fullmatch("snap[0-9]+",cmd):
                            raw = body.inner_text()
                            assert safe(raw)==raw and "公钥" not in raw
                            page.screenshot(path=out/(cmd+".png"),animations="disabled")
                        elif cmd:
                            target = button(page,cmd)
                            if width==390:
                                target.tap()
                            else:
                                target.click()
                        page.wait_for_timeout(550)
                except Exception as exc:
                    log("操作异常",type(exc).__name__)
        qa.first_run.no_work(root)
        config, = base.rglob("project.json")
        project = config.parent
        orders = qa.kit.run(app,"orders","--data",project)
        assert orders["limit"]==2 and len(orders["goals"])==1
        for file in project.rglob("*"):
            if file.is_file():
                data = file.read_bytes()
                assert OTHER.encode() not in data and json.dumps(OTHER)[1:-1].encode() not in data
        for rel in ("roster.md","guide/help.txt"):
            assert (src/rel).read_bytes()==(project/"samples"/rel).read_bytes()
        log("停机后唯一工程，额度 2 工单 1，未见第二句原文或 JSON 转义，两份副本与原件一致")
        if line=="stop":
            assert width==1280
            return
    raise AssertionError


if __name__=="__main__":
    try:
        qa.walk = walk
        qa.main(*(Path(x).resolve(strict=True) for x in sys.argv[1:]))
    except Exception as exc:
        log(type(exc).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(exc.__traceback__)][:5])
        sys.exit(1)
