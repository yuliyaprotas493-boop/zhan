"""Installed Chromium test with a single disposable owner, two tabs and no orders.

From the checkout, run python -B /path/to/test_two_tabs.py --app /absolute/path/to/start.py
Use --leader B for the peer-owned SSE variant. Output deliberately omits all URLs and bodies.
"""
import argparse
import fcntl
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path.cwd() / "scripts"))
from test_zhan_personal_start import desktop
from test_zhan_project_kit import run
from test_zhan_personal_intake import button

API = "/api/stage-e/"
SHELF = API + "project-shelf"
MARK = "仅供本次本机个人空间双页测试的想法。"
TITLE = "临时工程双页检查"
begin = monotonic()


def log(*items):
    print(f"+{monotonic()-begin:.3f}s", *items, flush=True)


class Watch:
    def __init__(self, page, name, origin):
        self.page = page
        self.name = name
        self.origin = origin
        self.initial = origin
        self.writes = []
        self.pending = []
        self.moving = False
        self.counts = {"SSE": 0, "launch": 0, "stale": 0}
        self.errors = []
        page.set_default_timeout(50000)
        page.route("**/*", self.guard)
        page.route_web_socket("**/*", self.deny_socket)
        page.on("pageerror", lambda _: self.errors.append("page"))
        page.on("response", self.response)
        page.on("requestfailed", self.failed)

    def deny_socket(self, socket):
        self.errors.append("ws")
        socket.close()

    def target(self, url):
        return "personal" if url.netloc == self.initial else "project"

    def response(self, response):
        url = urlsplit(response.url)
        if url.path == API + "events":
            self.counts["SSE"] += 1
            log(self.name, "SSE-response", self.target(url), response.status)
        elif url.path == API + "launch" and response.ok:
            self.counts["launch"] += 1
            log(self.name, "connected", self.target(url))

    def failed(self, request):
        url = urlsplit(request.url)
        if url.path == API + "events":
            log(self.name, "SSE-ended", self.target(url))
        elif url.path.startswith(API):
            log(self.name, "read-ended" if request.method == "GET" else "post-ended", self.target(url))

    def guard(self, route):
        req = route.request
        u = urlsplit(req.url)
        if (u.scheme == "http" and u.hostname == "127.0.0.1" and u.port
                and u.netloc == f"127.0.0.1:{u.port}" and not u.query and not u.fragment):
            if (self.name == "A" and self.moving and u.netloc != self.origin
                    and req.method == "GET" and req.is_navigation_request()
                    and u.path == "/stage-e-genui.html"):
                self.origin = u.netloc
                self.moving = False
                log("A", "navigate", "project")
            if u.netloc in (self.origin, self.initial):
                if req.method in ("GET", "HEAD"):
                    if u.path == API + "events":
                        log(self.name, "SSE-get", self.target(u))
                        if self.moving or u.netloc != self.origin:
                            self.counts["stale"] += 1
                    return route.continue_()
                if (req.method == "POST" and u.netloc == self.origin
                        and self.pending and self.pending[0] == u.path):
                    self.writes.append(self.pending.pop(0))
                    return route.continue_()
        self.errors.append("blocked")
        log(self.name, "unexpected-request", req.method, self.target(u))
        return route.abort()

    def snapshot(self):
        flags = self.page.evaluate("""([note, title]) => {
            const t = document.body.innerText
            return {note:t.includes(note), project:t.includes(title),
                    staleControls:[...document.querySelectorAll('button:enabled')].some(b =>
                      b.getClientRects().length && /^(工程项目|修改想法|新建工程|授权并新建工程|确认打开工程|返回个人空间|仅讨论)$/.test(b.innerText.trim())),
                    retired:/此工作区已关闭/.test(t),
                    anyControls:[...document.querySelectorAll('button:enabled,input:enabled,textarea:enabled,a[href]')].some(b=>b.getClientRects().length>0)}
        }""", [MARK, TITLE])
        log(self.name, "visible", *(f"{k}={int(v)}" for k,v in flags.items()))
        return flags


def launch_check(app, home, context, source, keys, leader):
    report = {}
    with desktop(app, home, report, cold=False, default_data=True) as link:
        origin = urlsplit(link).netloc
        a = context.new_page()
        left = Watch(a, "A", origin)
        left.pending.append(API + "launch")
        log("A", "open", "personal")
        with a.expect_response("**"+API+"events") as stream:
            a.goto(link, wait_until="commit")
        assert stream.value.ok and left.counts["launch"] == 1 and "#" not in a.url
        expect(button(a,"工程项目")).to_be_visible()
        b = context.new_page()
        right = Watch(b, "B", origin)
        log("B", "open", "personal")
        b.goto(a.url, wait_until="commit")
        expect(button(b,"工程项目")).to_be_visible()
        if leader == "B":
            log("A", "reload", "personal")
            with b.expect_response("**"+API+"events") as peer:
                a.reload(wait_until="commit")
            assert peer.value.ok
            expect(button(a, "工程项目")).to_be_visible()
        log("B", "save-discussion")
        right.pending.append(API + "deliberations")
        button(b,"说说我的想法").click()
        b.locator("textarea:visible").fill(MARK)
        with b.expect_response("**"+API+"deliberations") as saved:
            button(b,"仅讨论").click()
        assert saved.value.ok and saved.value.json()["actionAllowed"] is False
        expect(b.locator(".discussion")).to_contain_text(MARK)
        a.bring_to_front()
        log("A", "prepare")
        button(a, "菜单与对话").click()
        button(a, "工程项目").click()
        button(a,"新建工程").click()
        a.get_by_label("项目名称", exact=True).fill(TITLE)
        a.get_by_label("选择源码目录", exact=True).set_input_files(source)
        for role, label in (("engineer","工程作者公开身份"), ("reviewer","独审员公开身份")):
            a.get_by_label(label,exact=True).set_input_files(keys[role])
        left.pending.extend((SHELF+"/preview", SHELF+"/create", API+"launch"))
        button(a,"核对授权范围").click()
        expect(button(a, "授权并新建工程")).to_be_visible()
        assert right.snapshot()["note"]
        log("A", "confirm", "project")
        left.moving = right.moving = True
        with a.expect_response("**"+API+"launch",timeout=150000) as opened:
            with a.expect_response("**"+SHELF+"/create",timeout=130000) as sent:
                button(a,"授权并新建工程").click()
            assert sent.value.ok
            log("A", "switch-ack")
            acknowledged = right.snapshot()
        assert opened.value.ok and left.origin != origin
        expect(a.get_by_text("任务",exact=True).first).to_be_visible()
        assert "#" not in a.url and urlsplit(a.url).netloc == left.origin
        log("A", "project-ready")
        first = right.snapshot()
        b.bring_to_front()
        b.wait_for_timeout(4200)
        later = right.snapshot()
        b.wait_for_timeout(3500)
        final = right.snapshot()
        assert urlsplit(b.url).netloc == origin and "#" not in b.url
        log("B", "launches", right.counts["launch"], "old-event-gets", right.counts["stale"])
        log("A", "launches", left.counts["launch"], "old-event-gets", left.counts["stale"])
        assert not left.pending and not right.pending
        assert not left.errors and not right.errors
        assert left.counts["launch"] == 2 and right.counts["launch"] == 0
        assert right.writes == [API+"deliberations"]
        a.bring_to_front()
        with a.expect_response("**"+API+"workspaces") as listing:
            a.reload(wait_until="commit")
        state = listing.value.json()
        assert state["workspaces"] == [] and state["projectShelf"]["mode"] == "project"
        assert not left.snapshot()["note"]
        expect(a.get_by_text("任务",exact=True).first).to_be_visible()
        log("A", "project-reload-ok")
        root = home / ".local/share/zhan"
        project, = root.glob("zhan-projects-*/*/project")
        paths = [p / ".running" for p in (root / "personal", project)]
        for path in paths:
            with path.open("rb") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                raise AssertionError()
        assert run(app, "orders", "--data", project)["goals"] == []
        log("A", "both-locked", "zero-orders")
        context.close()
    assert report["exit"] == 0
    for path in paths:
        with path.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert run(app, "orders", "--data", project)["goals"] == []
    log("A", "clean-stop", "both-unlocked", "zero-orders")
    log("both", "total-old-event-gets", left.counts["stale"], right.counts["stale"])
    assert not left.errors and not right.errors and right.counts["launch"] == 0
    if any(s["note"] or s["project"] or s["staleControls"] or not s["retired"] or s["anyControls"]
           for s in (acknowledged, first, later, final)):
        log("B", "stale-ui")
        return 1
    if left.counts["stale"] or right.counts["stale"]:
        log("both", "old-event-retry")
        return 1
    log("both", "ok")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--leader", choices=["A", "B"], default="A")
    args = parser.parse_args()
    if sys.flags.optimize:
        raise ValueError()
    app = args.app.resolve(strict=True)
    os.umask(0o077)
    with TemporaryDirectory(prefix="zhan-tabs-") as temp:
        home = Path(temp)
        source = home / "source"
        source.mkdir()
        (source / "title.ts").write_text("export const label = 'sample'\n")
        log("fixture", "prepare")
        keys = {role:run(app,"identity","--role",role,"--member","fixture-"+role,
                         "--family","test-"+role,"--home",home/role)["public"]
                for role in ("engineer","reviewer")}
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
                                         args=["--disable-background-networking"],
                                         env=dict(PATH=os.defpath,HOME=str(home),LANG="C.UTF-8",TMPDIR=str(home)))
            try:
                ctx = browser.new_context(service_workers="block", viewport=dict(width=1280,height=844))
                return launch_check(app, home, ctx, source, keys, args.leader)
            finally:
                browser.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        line = next((f.lineno for f in reversed(traceback.extract_tb(exc.__traceback__))
                     if f.filename == __file__), 0)
        log("test", type(exc).__name__, "step", line)
        sys.exit(2)
