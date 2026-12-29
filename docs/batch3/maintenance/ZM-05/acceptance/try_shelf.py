"""Disposable owner UI walk. Accept button labels only, never an arbitrary path or URL."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
import os,sys,re,json,traceback,hashlib,base64
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parent))
import runpy
fixture=runpy.run_path(str(Path(__file__).resolve().with_name("baseline.py")))
globals().update({k:fixture[k] for k in "button row kit first_run fixtures record IDEA OTHER TITLE".split()})

def log(*args):
    print(*args,flush=True)

def safe(s):
    assert not re.search(r"https?://|/workspace/|launch=|Bearer ",s,re.I)
    return re.sub(r"[0-9a-zA-Z_+=/-]{24,}","［已隐藏］",s)

@contextmanager
def session(b,app,root,width,src,ids):
    with first_run.serve(app,root,"default",{}) as links:
        ctx=b.new_context(viewport=dict(width=width,height=844),has_touch=width<800,is_mobile=width<800,service_workers="block")
        issues=[]
        def guard(route):
            r=route.request
            u=urlsplit(r.url)
            path=u.path
            if u.scheme=="http" and re.fullmatch("127[.]0[.]0[.]1:[0-9]+",u.netloc) and "token=" not in u.query:
                if r.method in ("GET","HEAD"):
                    if "/project-shelf" in path: log("GET","清单" if path.endswith("shelf") else "检查工程")
                    if "/personal-intake" in path: log("GET","标题" if path.endswith("intake") else "选定想法")
                    return route.continue_()
                op=path.split("/")[-1]
                if r.method=="POST" and (path in ("/api/stage-e/launch","/api/stage-e/deliberations") or
                     path.startswith("/api/stage-e/project-shelf/") and op in ("preview","create","return","reopen") or
                     path.startswith("/api/stage-e/personal-intake/")):
                    try:
                        if "personal-intake" in path:
                            op="issue"
                            assert set(r.post_data_json)=={"preview"}
                        if op in ("preview","create"):
                            request=r.post_data_json
                            form=request["form"]
                            assert set(form)=={"title","engineer","reviewer","orders","files"}
                            assert form["title"]==TITLE and form["orders"]==2
                            assert all(person in [json.loads(f.read_bytes()) for f in ids.values()] for person in [form["engineer"],form["reviewer"]])
                            files=form["files"]
                            assert len(files)==2
                            contents=[]
                            for file in files:
                                assert set(file)=={"path","size","sha256"}
                                assert file["path"] in ("roster.md","guide/help.txt","help.txt","copy/roster.md","copy/guide/help.txt")
                                raw=(src/("roster.md" if file["path"].endswith("roster.md") else "guide/help.txt")).read_bytes()
                                assert len(raw)==file["size"] and hashlib.sha256(raw).hexdigest()==file["sha256"]
                                contents.append(base64.b64encode(raw).decode())
                            if op=="preview":
                                assert set(request)=={"form"}
                            else:
                                assert set(request)=={"form","preview","contents"} and request["contents"]==contents
                            log("范围",[(f["path"],f["size"]) for f in files],"源码内容",op=="create")
                        log("POST",op)
                        return route.continue_()
                    except Exception:
                        issues.append("scope")
            issues.append(r.method)
            return route.abort()
        ctx.route("**/*",guard)
        ctx.route_web_socket("**/*",lambda ws:(issues.append("WS"),ws.close()))
        p=ctx.new_page()
        p.set_default_timeout(8000)
        p.on("pageerror",lambda _:issues.append("pageerror"))
        try:
            with p.expect_response("**/api/stage-e/launch",timeout=35000) as ticket:
                p.goto(next(links),timeout=35000)
            assert ticket.value.ok
            expect(button(p,"记一件事")).to_be_visible(timeout=30000)
            yield p
        finally:
            ctx.close()
            log("阻断或异常",issues)
            assert not issues


def walk(b,app,out,base,src,ids):
    root=base/".local/share/zhan/personal"
    width=390
    while True:
        with session(b,app,root,width,src,ids) as p:
            while True:
                p.wait_for_timeout(750)
                try:
                    log("页面",safe(p.locator("body").inner_text())[:780].replace("\n"," "),"横溢",p.evaluate("document.documentElement.scrollWidth-innerWidth"))
                except Exception: log("页面切换或未显示")
                try: line=input().strip()
                except EOFError: return
                log("操作",safe(line))
                if line=="stop":return
                if line=="cold":
                    width=1280
                    break
                try:
                    for cmd in line.split(","):
                        if cmd=="note" or cmd=="other":
                            record(p,IDEA if cmd=="note" else OTHER)
                            button(p,"返回").tap()
                        elif cmd.startswith("snap"):
                            assert re.fullmatch("snap[0-9]+",cmd)
                            safe(p.locator("body").inner_text())
                            p.screenshot(path=out/(cmd+".png"),animations="disabled")
                        elif cmd=="buttons":
                            log(safe(str(p.get_by_role("button").evaluate_all("es=>es.map(e=>[e.getAttribute('aria-label')||e.innerText,e.disabled])"))))
                            log(safe(str(p.locator("input").evaluate_all("es=>es.map(e=>[e.type,e.placeholder,e.multiple,e.hasAttribute('webkitdirectory')])"))))
                        elif cmd=="keys":
                            visible=p.locator("body").inner_text()
                            log("公钥逐字出现",[json.loads(x.read_bytes())["public_key"] in visible for x in ids.values()])
                        elif cmd=="name": p.locator("input[type=text]:visible,input:not([type]):visible").first.fill(TITLE)
                        elif cmd=="number":p.locator("input[type=number]").first.fill("2")
                        elif cmd.startswith("file"):
                            action=cmd[5:]
                            data={"dir":src,"pair":[src/"roster.md",src/"guide/help.txt"],**ids}[action]
                            p.locator("input[type=file]").nth(int(cmd[4])).set_input_files(data)
                        elif cmd=="ack":p.get_by_role("checkbox").last.check()
                        elif cmd=="esc":p.keyboard.press("Escape")
                        elif cmd=="tab":p.keyboard.press("Tab")
                        elif cmd=="enter":p.keyboard.press("Enter")
                        elif cmd=="focus":log(safe(p.evaluate("document.activeElement.getAttribute('aria-label')||document.activeElement.innerText")[:60]))
                        elif cmd=="narrow":p.set_viewport_size(dict(width=320,height=600))
                        elif cmd=="mobile":p.set_viewport_size(dict(width=390,height=844))
                        elif cmd=="load":p.wait_for_timeout(2200)
                        elif cmd:
                            target=button(p,cmd)
                            if width==390:target.tap()
                            else:target.click()
                        p.wait_for_timeout(480)
                except Exception as e:log("操作异常",type(e).__name__)
        first_run.no_work(root)


def main(app,out):
    os.umask(0o077)
    assert __debug__ and os.nice(0)>=9
    with TemporaryDirectory() as tmp,sync_playwright() as pw:
        os.environ.update(HOME=tmp,XDG_DATA_HOME=tmp+"/.local/share",TMPDIR=tmp)
        rev=kit.run(app,"check")["revision"]
        assert re.fullmatch("[0-9a-f]{40}",rev)
        log("版本",rev)
        src,ids=fixtures(app,Path(tmp))
        b=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                             args=["--disable-background-networking","--no-proxy-server"])
        log("Chromium",b.version)
        walk(b,app,out,Path(tmp),src,ids)
        b.close()
if __name__=="__main__":
    try:main(*(Path(x).resolve(strict=True) for x in sys.argv[1:]))
    except Exception as e:
        log(type(e).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(e.__traceback__)][:5])
        sys.exit(1)
