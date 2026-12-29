"""Real Chromium check of a packaged launch with no paths, keys, or project."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


@contextmanager
def desktop(app, home, report, *, cold, default_data=False):
    # A private terminal is the default. On restart let the desktop accept
    # the request without redeeming it, then exercise the same-ticket fallback.
    env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=str(home), TMPDIR=str(home),
               XDG_DATA_HOME=str(home/"data"), BROWSER="/bin/true %s")
    if default_data:
        del env['XDG_DATA_HOME']
    begin = time.monotonic()
    master, slave=pty.openpty()
    proc = subprocess.Popen([app,*(["start","--browser"] if cold else [])], cwd=home, stdin=subprocess.DEVNULL, env=env,
                            stdout=slave, stderr=subprocess.PIPE)
    os.close(slave)
    try:
        buf = b""
        while True:
            timeout = 100 - (time.monotonic()-begin)
            if timeout <= 0 or not select.select([master], [], [], timeout)[0]:
                raise TimeoutError("no browser handoff")
            data = os.read(master, 4096)
            if not data:
                raise RuntimeError("desktop launch failed")
            lines = (buf + data).split(b"\n")
            buf = lines.pop()
            for line in lines:
                assert b"owner JSON" not in line
                if line.startswith(b"http://127.0.0.1:"):
                    assert b"#launch=" in line
                    report["readyMs"] = round((time.monotonic()-begin)*1000)
                    yield line.decode().strip()
                    return
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        try:
            proc.communicate(timeout=35)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        report["exit"] = proc.returncode


def check_page(browser, url, width, dest, report, *, cold):
    ctxt = browser.new_context(service_workers="block", viewport=dict(width=width, height=844),
                               is_mobile=width<800, has_touch=width<800)
    posts, errors, origins = [], [], set()
    allowed = ["launch","dialogue/search"] if cold else ["launch", "deliberations"]
    def policy(route):
        req = route.request
        u = urlsplit(req.url)
        if u.scheme == "http" and u.hostname == "127.0.0.1" and "token=" not in u.query:
            origins.add(u.netloc)
            if len(origins)==1:
                if req.method in ("GET", "HEAD"):
                    return route.continue_()
                action = u.path.removeprefix("/api/stage-e/")
                if req.method=="POST" and allowed[len(posts):len(posts)+1]==[action]:
                    if action=="dialogue/search":
                        assert req.post_data_json=={"query":"一个下午"}
                    posts.append(action)
                    return route.continue_()
        errors.append(req.method)
        return route.abort()
    def stop(socket):
        errors.append("socket")
        socket.close()
    ctxt.route("**/*",policy)
    ctxt.route_web_socket("**/*",stop)
    page = ctxt.new_page()
    page.set_default_timeout(45000)
    page.on("pageerror", lambda err: errors.append("page"))
    text = "我想腾出一个下午，陪家人走一走。"
    name = "cold" if cold else "first"
    def shot(stage):
        assert not urlsplit(page.url).fragment
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=dest/(name+"-"+stage+".png"))
    try:
        with page.expect_response("**/api/stage-e/launch") as launch:
            try:
                page.goto(url, wait_until="commit")
            except Exception:
                raise RuntimeError("private launch failed") from None
        assert launch.value.ok
        def button(label):
            return page.get_by_role("button",name=label,exact=True).first
        expect(button("菜单与对话")).to_be_visible(timeout=45000)
        listing=page.evaluate('async()=> (await fetch("/api/stage-e/workspaces")).json()')
        assert listing["personalSpace"]=="discussion-only" and not listing["workspaces"] and listing["deliberations"] is True
        assert page.evaluate('async()=> (await fetch("/api/stage-e/integration")).json()').get("liveDispatch") is False
        report["liveDispatch"]=False
        report["initialWorkspaces"]=len(listing["workspaces"])
        if cold:
            button("菜单与对话").click()
            search=page.get_by_role("searchbox",name="搜索工作台")
            expect(button("打开对话")).to_be_visible(timeout=45000)
            with page.expect_response("**/api/stage-e/dialogue/search") as found_chat:
                search.fill("一个下午")
            assert found_chat.value.ok and not found_chat.value.json()["actionAllowed"]
            found=page.get_by_role("group",name="搜索结果").get_by_role("button")
            expect(found).to_have_count(1, timeout=45000)
            expect(found).to_contain_text(text)
            shot("found")
            found.click()
        else:
            expect(button("说说我的想法")).to_be_visible(timeout=45000)
            example = '把“旧词”改成“新词”'
            expect(button("和Muse对话")).to_be_visible(timeout=45000)
            expect(button("BOT")).to_be_visible()
            expect(button("蜂群")).to_be_visible()
            expect(page.locator(".org-home .card")).to_have_count(0)
            shot("home")
            button("说说我的想法").click()
            box=page.locator("textarea:visible")
            scope = page.locator("#wish-scope")
            expect(scope).to_contain_text(example)
            expect(scope).to_contain_text("不会派工")
            expect(scope).to_contain_text("仅讨论")
            expect(scope).to_contain_text("交给工程")
            box.fill(example)
            page.set_viewport_size(dict(width=320, height=640))
            private = page.get_by_role("checkbox",name="隐藏列表预览")
            private.check()
            expect(scope).to_contain_text("只供讨论")
            expect(scope).not_to_contain_text("交给工程")
            expect(button("仅讨论")).to_be_in_viewport()
            shot("private")
            private.uncheck()
            expect(scope).to_contain_text("交给工程")
            expect(button("仅讨论")).to_be_in_viewport()
            shot("example")
            page.set_viewport_size(dict(width=width, height=844))
            box.fill(text)
            expect(button("交给绽")).to_have_count(0)
            shot("write")
            with page.expect_response("**/api/stage-e/deliberations") as saved:
                box.press("Control+Enter")
            assert saved.value.ok and saved.value.json()["actionAllowed"] is False
        expect(page.locator(".discussion").get_by_text(text,exact=True).first).to_be_visible(timeout=45000)
        expect(button("交给工程")).to_have_count(0)
        shot("idea")
        assert posts == allowed and not errors
    finally:
        ctxt.close()
        report["posts"]=posts
        report["errors"]=errors
        assert not errors


def main(app, dest):
    assert not sys.flags.optimize
    dest.mkdir(mode=0o700)
    info = json.loads(subprocess.check_output([sys.executable,"-IB",app,"check"]))
    result = {"revision":info["revision"], "mode":info["mode"],"sessions":[]}
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        home=Path(tmp)
        data=home/"data"/"zhan"/"personal"
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            result["chromium"] = browser.version
            for cold,width in ((False,390),(True,1280)):
                row = dict(cold=cold,width=width)
                result["sessions"].append(row)
                with desktop(app,home,row,cold=cold) as url:
                    check_page(browser,url,width,dest,row,cold=cold)
                assert row["exit"]==0
                assert not (data/"work").exists() and not list((data/"desk/goals").iterdir())
                assert not any((data/k).exists() for k in ("engineer.json","reviewer.json","project.json","samples"))
                row["orderStatus"]=json.loads(subprocess.check_output([sys.executable,"-IB",app,"orders","--data",data]))
                assert row["orderStatus"]==dict(limit=0,goals=[],personalSpace="discussion-only")
        finally:
            browser.close()
            (dest/"sessions.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app",required=True,type=Path)
    cli.add_argument("--output",required=True,type=Path)
    args=cli.parse_args()
    os.umask(0o077)
    main(args.app.resolve(strict=True),args.output)
