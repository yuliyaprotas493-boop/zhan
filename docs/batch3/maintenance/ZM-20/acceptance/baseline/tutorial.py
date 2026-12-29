"""ZM-20. Adapted browser and offline checks from ZM-18 acceptance."""
import argparse
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from traceback import extract_tb
from urllib.parse import urlsplit
from zipfile import ZipFile
import json
import os
import re
import stat
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = Path("/opt/zhan-history/site-11")
FIX = json.loads((HERE / "fixtures.json").read_bytes())
API = "/api/stage-e/"
SHELF = API + "project-shelf"
COM = SHELF + "/commissions/"
INTAKE = API + "personal-intake"
LAUNCH = API + "launch"
NOTE = API + "deliberations"
DESK = API + "workspaces"
NEW = "选择文件新建工程"
GRANT = "授权新建并交办"
OPEN = "打开并交办"
REGISTER = "授权并新建工程"
RECEIVE = "下载完整试用副本"
SIGN = "签收本次交付"

# Check the public PEM opening delimiter and the one-use browser handoff marker.
PEM_BEGIN = b"-----BEGIN %s-----"
PRIVATE = [PEM_BEGIN % b"PRIVATE KEY", b"#launch="]
BASE = HERE.parent.parent / "selfhost/zhan-project-81fa78b6/zhan-project-81fa78b6.zip"
def sha(raw):
    return sha256(raw).hexdigest()


def read_tree(root):
    assert root.is_dir() and not any(p.is_symlink() for p in root.rglob("*"))
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def write_tree(root, contents):
    root.mkdir()
    for name, raw in contents.items():
        path = root / name
        assert path.resolve().is_relative_to(root)
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(raw)
    assert read_tree(root) == contents


def install(args, root):
    # Always compare the already-installed packet. No install tree is modified.
    root = args.zip.parent
    assert sha(args.zip.read_bytes()) == args.sha256
    with ZipFile(args.zip) as z:
        files = set()
        for item in z.infolist():
            dest = root / item.filename
            assert dest.resolve().is_relative_to(root) and not stat.S_ISLNK(item.external_attr >> 16)
            assert not dest.is_symlink()
            if not item.is_dir():
                assert dest.is_file() and dest.read_bytes() == z.read(item)
                files.add(dest)
    app = root / "zhan-project/start.py"
    assert {f for f in app.parent.rglob("*") if f.is_file()} == files
    assert app.is_file() and os.access(app, os.X_OK)
    return app


def btn(scope, label):
    return scope.get_by_role("button", name=label, exact=True).first


def area(p):
    return p.get_by_role("dialog").last


def millis(start):
    return round((monotonic() - start) * 1000)


class Run:
    def __init__(self, args, root, out, row):
        self.args, self.out, self.row = args, out, row
        self.app = install(args, root)
        self.home = root / "h"
        self.home.mkdir()
        self.env = dict(PATH=os.defpath, HOME=str(self.home), TMPDIR=str(self.home), LANG="C.UTF-8",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")
        self.data = self.home / ".local/share/zhan"

        self.mobile = args.width == 390
        self.w = args.width
        self.forbidden = PRIVATE
        self.old = args.route == 'baseline'
        self.negative = self.existing = self.cancel = False
        self.limit = 1
        self.case = dict(FIX, title="安装说明用语修订",select="files")
        assert sha(BASE.read_bytes()) == FIX['sha256']
        with ZipFile(BASE) as z:
            assert len(z.namelist()) == 261
            self.raw = {k:z.read(v['path']) for k,v in FIX['files'].items()}
        self.expected = {k:v.replace(FIX['before'].encode(),FIX['after'].encode()) for k,v in self.raw.items()}
        self.sha_in = {k:sha(v) for k,v in self.raw.items()}
        self.sha_out = {k:sha(v) for k,v in self.expected.items()}
        assert all(self.sha_in[k]==v['source'] and self.sha_out[k]==v['result'] for k,v in FIX['files'].items())
        self.source = self.home / "allowed"
        write_tree(self.source,self.raw)
        self.plan = dict(before=FIX['before'],after=FIX['after'],matches={'README.md':1})
        row.update(manifest=sha((self.app.parent / "manifest.json").read_bytes()),
                   checkedRevision=self.cli("check")["revision"], sources=self.sha_in, expected=self.sha_out,
                   title=self.case["title"], original=self.case["wish"], plan=self.plan, limit=self.limit,
                   viewport=[self.w, 844], touch=self.mobile, sessions=[], network=[], blocked=[], actions=[],
                   controls=[], snapshots=[])
        assert row["checkedRevision"] == args.revision
        self.actions = row["actions"]
        self.project = None
        self.group = "setup"
        self.armed = []
        self.switch = False
        self.selected = False

    def cli(self, action, *opts):
        assert action in ("check", "orders", "trial", "verify")
        result = subprocess.run([sys.executable, "-IB", str(self.app), action, *map(str, opts)],
            cwd=self.home, env=self.env, capture_output=True, timeout=240)
        assert result.returncode == 0, action
        return json.loads(result.stdout)

    def private(self, data):
        assert all(item not in data for item in self.forbidden)
        assert not any(b64encode(item) in data for item in PRIVATE[:4])
        assert not re.search(rb'"(private_key|privateKey|ownerToken)"\s*:', data)

    def audit_zip(self, path):
        with ZipFile(path) as z:
            assert len(set(z.namelist())) == len(z.namelist())
            for name in z.namelist():
                self.private(name.encode())
                self.private(z.read(name))

    def intercept(self, route):
        req = route.request
        u = urlsplit(req.url)
        valid = (u.scheme == "http" and u.hostname == "127.0.0.1" and u.port and not u.fragment
                 and u.netloc == f"127.0.0.1:{u.port}" and (not u.query or
                 (u.path == SHELF + "/follow-ups" and u.query == "view=progress")))
        if valid and self.switch and req.method == "GET" and req.is_navigation_request() and (
                u.path == "/stage-e-genui.html" and u.netloc != self.origin):
            self.origin, self.switch = u.netloc, False
        if valid and u.netloc == self.origin:
            if req.method in ("GET", "HEAD"):
                if not u.path.startswith(INTAKE) or (self.old and self.selected):
                    return route.continue_()
            if req.method == "POST" and self.armed and re.fullmatch(self.armed[0], u.path):
                self.armed.pop(0)
                if u.path.startswith(SHELF):
                    self.private(req.post_data_buffer or b"")
                    if u.path.endswith("/programs"):
                        if self.armed == [COM + "prepare"]:
                            assert req.post_data_json == {"session": self.topic["session"]}
                            self.row.setdefault("programsFields", []).append(sorted(req.post_data_json))
                        assert not any(b64encode(raw) in req.post_data_buffer for raw in self.raw.values())
                return route.continue_()
        self.row["blocked"].append([self.group, req.method, bool(valid), u.netloc == self.origin,
                                     u.path.rsplit("/", 1)[-1] if re.fullmatch("[a-z-]{1,22}", u.path.rsplit("/", 1)[-1]) else "opaque"])
        print("Blocked", self.row["blocked"][-1], flush=True)
        return route.abort()

    def observe(self, response):
        u = urlsplit(response.url)
        if response.request.method == "POST" or u.path.startswith((INTAKE, SHELF)):
            name = u.path.rsplit("/", 1)[-1]
            if len(name) >= 24:
                name = "opaque"
            self.row["network"].append([self.group, response.request.method, name, response.status])
            if response.request.method == "POST":
                print("POST", self.group, name, response.status, flush=True)

    @contextmanager
    def desktop(self, browser):
        session = {}
        self.row["sessions"].append(session)
        with desktop(self.app, self.home, session, cold=False, default_data=True) as link:
            self.origin = urlsplit(link).netloc
            self.armed, self.switch, self.selected = [LAUNCH], False, False
            ctx = browser.new_context(viewport=dict(width=self.w, height=844), is_mobile=self.mobile,
                    has_touch=self.mobile, service_workers="block", timezone_id="Asia/Shanghai")
            ctx.route("**/*", self.intercept)
            ctx.route_web_socket("**/*", lambda ws: (self.row["blocked"].append("socket"), ws.close()))
            p = self.p = ctx.new_page()
            p.set_default_timeout(45000)
            p.on("pageerror", lambda e: self.row["blocked"].append("page-error"))
            p.on("dialog", lambda d: (self.row["blocked"].append("unexpected-dialog"), d.dismiss()))
            p.on("response", self.observe)
            try:
                with p.expect_response("**" + LAUNCH, timeout=100000) as launch:
                    p.goto(link, wait_until="commit")
                assert launch.value.ok and not self.armed and not self.switch
                expect(btn(p, "工程项目")).to_be_visible(timeout=60000)
                assert not urlsplit(p.url).fragment
                yield
                assert not self.row["blocked"] and not self.armed and not self.switch
            except Exception:
                if not p.is_closed() and not urlsplit(p.url).fragment:
                    try:
                        body = p.locator("body").inner_text(timeout=2000)
                        self.row["diagnosticButtons"] = [
                            x for x in p.get_by_role("button").all_inner_texts()
                            if re.fullmatch("[一-龥 ＋·，。]{1,22}", x)]
                        panel = area(p)
                        if panel.is_visible():
                            detail = panel.inner_text(timeout=2000)
                            self.private(detail.encode())
                            self.row["diagnosticDialog"] = detail.splitlines()
                    except Exception:
                        pass
                raise
            finally:
                ctx.close()
        assert session["exit"] == 0

    def picture(self, name, scope):
        p = self.p
        assert not urlsplit(p.url).fragment and not self.row["blocked"]
        content = scope.inner_text()
        self.private(content.encode())
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert scope.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        assert all(x not in p.locator("body").inner_text() for x in ("#launch=", str(self.home)))
        self.row["snapshots"].append(dict(name=name, text=content.splitlines()))
        p.screenshot(path=self.out / (name + ".png"), animations="disabled")

    def write_action(self, label, kind, method, tabs=0, **extra):
        self.actions.append(dict(group=self.group, label=label, kind=kind, method=method, tabs=tabs, **extra))
        print(self.args.run, self.group, label, method, tabs, flush=True)

    def tab_to(self, target):
        expect(target).to_be_visible(timeout=60000)
        for n in range(100):
            if target.evaluate("el => el === document.activeElement"):
                return n
            self.p.keyboard.press("Tab")
        raise AssertionError("target outside keyboard traversal")

    def act(self, label, target=None, *, grant=False, again=False):
        assert label not in (SIGN, "退回修改", "允许复用并送独审")
        target = btn(self.p, label) if target is None else target
        expect(target).to_be_visible(timeout=90000)
        tabs = 0
        if self.mobile:
            method = "tap"
            target.tap(timeout=60000)
        elif not self.mobile:
            method = "Enter"
            tabs = self.tab_to(target)
            self.p.keyboard.press("Enter")
        else:
            method = "click"
            target.click(timeout=60000)
        self.write_action(label, "activate", method, tabs, authorization=grant, reselect=again)

    def field(self, label, target, value):
        tabs = 0
        if self.mobile:
            target.tap()
            target.fill(value)
            method = "tap-fill"
        elif not self.mobile:
            tabs = self.tab_to(target)
            self.p.keyboard.press("Control+a")
            self.p.keyboard.insert_text(value)
            method = "keyboard"
        else:
            target.fill(value)
            method = "fill"
        expect(target).to_have_value(value)
        self.write_action(label, "field", method, tabs)

    def select(self, source):
        directory = self.case["select"] == "directory"
        label = "选择文本目录" if directory else "选择文本文件"
        control = self.p.get_by_label(label, exact=True)
        assert control.count() == 1
        target = source if directory else sorted(source.iterdir())
        control.set_input_files(target)
        self.write_action(label, "selection", "browser-file-input")

    def post(self, path, label, target=None, *, grant=False, rejected=False, programs=False):
        assert not self.armed
        self.armed = ([SHELF + "/programs"] if programs else []) + [path]
        with self.p.expect_response(lambda r: urlsplit(r.url).path == path and r.request.method == "POST",
                                    timeout=180000) as result:
            self.act(label, target, grant=grant)
        reply = result.value
        assert not self.armed and not self.row["blocked"]
        if rejected:
            assert 400 <= reply.status < 500
            self.row["rejectedStatus"] = reply.status
        else:
            assert reply.ok
        if path.startswith(SHELF):
            self.private(reply.body())
        return reply

    def switch_to(self, path, label, *, grant=False, focused=False):
        assert not self.armed
        old = self.origin
        self.switch = True
        self.armed = [path, LAUNCH]
        with self.p.expect_response(lambda r: r.ok and urlsplit(r.url).path == DESK
            and urlsplit(r.url).netloc != old, timeout=245000) as workspace:
            with self.p.expect_response("**" + LAUNCH, timeout=220000) as launch:
                with self.p.expect_response("**" + path, timeout=200000) as sent:
                    self.act(label, grant=grant)
        assert sent.value.ok and launch.value.ok and not self.armed and not self.switch
        assert self.origin != old and not self.row["blocked"] and "#" not in self.p.url
        data = workspace.value.json()
        if path.endswith("/return"):
            expect(btn(self.p, "工程项目")).to_be_visible(timeout=60000)
        else:
            assert data["development"]["calls"] == 0 and data["development"]["localText"] is True
            self.row["controls"].append({"focus": bool(focused), "calls": data["development"]["calls"]})
        return sent.value.request.post_data_json, data["projectShelf"].get("focusGoal") if focused else None

    def no_order(self):
        projects = list(self.data.glob("zhan-projects-*/*/project"))
        if self.project is None:
            assert not projects and not list(self.data.glob("zhan-projects-*/*/started-*.json"))
        else:
            assert projects == [self.project]
            assert self.cli("orders", "--data", self.project) == dict(limit=self.limit, goals=[])
            assert not list((self.project / "work/goals").glob("g-*"))
        self.row.setdefault("emptyChecks", []).append(dict(group=self.group, projects=len(projects), orders=0))
        self.intact()

    def intact(self):
        assert read_tree(self.source) == self.raw

        if self.project:
            for src in (self.project / "samples", self.project.parent / "reference/samples"):
                assert read_tree(src) == self.raw

    def scenario(self,browser):
        self.group='first'
        with self.desktop(browser):
            p=self.p
            self.picture("01-home",p.locator("body"))
            self.act("说说我的想法")
            box=p.locator("textarea:visible")
            expect(box).to_be_visible()
            expect(box).to_have_value("")
            self.picture("02-entry",p.locator("body"))
            self.row["entryFields"]=p.locator("body").get_by_role("textbox").count()
            self.row["entryButtons"]=p.locator("body").get_by_role("button").all_inner_texts()
            if not self.old:
                self.candidate()
                return
            assert self.row["entryFields"]==1 and "本机改词" not in p.locator("body").inner_text()
            wish=self.raw["README.md"].decode().splitlines()[22].removeprefix("> ")
            assert wish=="把“私有窗口”改成“仅自己可见的窗口”"
            self.row["original"]=wish
            self.field("想法",box,wish)
            self.picture("03-example",p.locator("body"))
            saved=self.post(NOTE,"仅讨论").json()
            assert saved["actionAllowed"] is False
            self.row["originalInSaveResponse"]=saved.get("original")==wish
            discussion=p.locator(".discussion")
            expect(discussion).to_be_visible()
            p.wait_for_timeout(1000)
            self.picture("03-saved",discussion)
            self.row["savedButtons"]=discussion.get_by_role("button").all_inner_texts()
            self.row["guideDispatch"]=btn(discussion,"交给工程").is_visible()
            self.no_order()
        self.no_order()
        self.row.update(authorizations=0)

    def summarize(self):
        self.row['activations']=sum(x['kind']=='activate' for x in self.actions)
        self.row['tabs']=sum(x['tabs'] for x in self.actions)
        self.row['grants']=sum(x.get('authorization',False) for x in self.actions)

    def run(self):
        os.environ.clear()
        os.environ.update(self.env)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(timeout=150000,executable_path="/usr/bin/chromium", env=self.env,
                    args=["--disable-background-networking", "--disable-sync", "--no-first-run",
                          "--disable-component-update", "--disable-domain-reliability", "--no-proxy-server",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            self.row["chromium"] = browser.version
            try:
                self.scenario(browser)
            finally:
                browser.close()
                self.summarize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument("--zip", type=Path, default=BASE)
    parser.add_argument("--sha256",default=FIX["sha256"])
    parser.add_argument("--revision",default=FIX["revision"])
    parser.add_argument("--width",type=int,choices=(390,1280),required=True)
    parser.add_argument("--route",default="baseline")
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    assert not sys.flags.optimize and sys.flags.dont_write_bytecode
    assert sys.platform == "linux" and os.nice(0)>=15
    assert re.fullmatch("[a-f0-9]{40}", args.revision) and re.fullmatch("[a-f0-9]{64}", args.sha256)
    assert re.fullmatch("[a-zA-Z0-9][-._a-zA-Z0-9]{0,63}", args.run)
    args.zip = args.zip.resolve(strict=True)
    assert args.zip.is_file() and args.zip.is_relative_to("/workspace")
    os.umask(0o077)
    out = HERE / args.run
    out.mkdir()
    row = dict(cpuCount=len(os.sched_getaffinity(0)), niceness=os.nice(0), route=args.route, width=args.width, revision=args.revision, zip=args.sha256,
               definitions={n: sha((HERE / n).read_bytes()) for n in
                            ("PROTOCOL.md", "fixtures.json", "tutorial.py")}, status="incomplete")
    try:
        with TemporaryDirectory(dir=HERE.parent, prefix="q") as path:
            global desktop, expect, sync_playwright
            os.environ.clear()
            os.environ.update(dict(HOME=path, TMPDIR=path, LANG="C.UTF-8", PATH=os.defpath))
            sys.path.append(str(REPO / "scripts"))
            from playwright.sync_api import expect, sync_playwright
            from test_zhan_personal_start import desktop
            from offline_processes import adopt_orphans, collect_orphans
            adopt_orphans()
            try:
                Run(args, Path(path), out, row).run()
            finally:
                row["collectedChildren"] = collect_orphans()
                install(args, Path(path))
                row["zipEqualBeforeAndAfter"] = True
        row["status"] = "pass"
    except BaseException as exc:
        if not row.get("sessions"): print(str(exc)[-2000:])
        row.update(interrupted=type(exc).__name__, frames=[
            [f.name, f.lineno] for f in extract_tb(exc.__traceback__) if f.filename == __file__])
    filename = "result.json" if row["status"] == "pass" else "incomplete.json"
    (out / filename).write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    print(args.run, row["status"], row.get("frames", []), flush=True)
    return 0 if row["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
