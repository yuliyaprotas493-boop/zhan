"""Installed browser check. Read only the actual directory and user-opened profiles."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
import localui

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "scripts"))
from test_zhan_personal_start import desktop

CHECK = HERE.parents[1] / "ZM-01/acceptance/frozen/check.py"
ORIGINAL = "628a07ac24ac2558d1f4a119271c91c53af350e4"
ARCHIVE = "bfe76dc10b0a4296d933712ff88000e8e7618a3e6014214d5f073bddbb3060ce"
GROUP = {"seats": "常设席位", "bots": "常驻 BOT", "operators": "本地执行成员"}
COUNTS = [7, 14, 5]
PHRASES = {
    "预算": ["资源总管"], "统一架构": ["总架构师"], "履历": ["吏部"],
    "验收": ["独立审查官", "Muse（总指挥）"], "复核": ["兵部二席", "项目汇总负责人"],
    "授权项目": ["文件核验员 " + str(i) for i in range(1, 5)], "椰林降雪": [],
}
API = "/api/stage-e/"
DIR = API + "directory"
PROFILES = API + "members/"


def digest(b):
    return sha256(b).hexdigest()


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


def empty(data):
    return {k: [] for k in data}


def identity(group, member):
    return member["founder" if group == "seats" else "id"]


def names(data, field="name", text=""):
    return {k: [x["name"] for x in data[k] if text in x[field]] for k in GROUP}


def signature(data):
    return {k: [dict(name=x["name"], purpose=x["purpose"], status=x["status"]) for x in data[k]]
            for k in GROUP}


def validate(data):
    assert [len(data[k]) for k in GROUP] == COUNTS
    assert len({identity(k, x) for k in GROUP for x in data[k]}) == sum(COUNTS)
    assert all(x["receipts"] == 0 for x in data["operators"])
    for phrase, found in PHRASES.items():
        assert names(data, "name", phrase) == empty(GROUP)
        assert sum(names(data, "purpose", phrase).values(), []) == found
    assert all(re.search("[一-鿿]{2,}", x["purpose"]) for x in data["seats"])


class Inspection:
    def __init__(self, app, page, url, result, out):
        self.app, self.p, self.log, self.out = app, page, result, out
        self.origin = urlsplit(url).netloc
        assert urlsplit(url).hostname == "127.0.0.1"
        self.writes = result["writes"] = []
        self.failures = result["errors"] = []
        self.queries = result["queries"] = []
        self.profiles = result["profiles"] = []
        self.requests = []
        self.directories = []
        self.members = []
        self.errors = result["defects"] = []
        page.set_default_timeout(25000)
        page.route("**/*", self.guard)
        page.route_web_socket("**/*", lambda socket: (self.failures.append("socket"), socket.close()))
        page.on("pageerror", lambda e: self.failures.append(type(e).__name__))
        page.on("response", self.observe)
        with page.expect_response("**" + API + "launch") as response:
            try:
                page.goto(url, wait_until="commit")
            except Exception:
                raise RuntimeError("Desktop connection failed") from None
        assert response.value.ok
        expect(button(page, "菜单与对话")).to_be_visible()
        assert not urlsplit(page.url).fragment
        drawer = page.get_by_role("complementary", name="工具抽屉")
        self.panel = drawer.get_by_role("region", name="成员与职责", exact=True)
        self.fields = drawer.get_by_role("searchbox").or_(drawer.get_by_role("textbox"))
        self.first = self.fields.first

    def guard(self, route):
        r = route.request
        u = urlsplit(r.url)
        if u.scheme == "http" and u.netloc == self.origin and not u.fragment and not u.query:
            if r.method == "GET":
                self.requests.append(u.path)
                return route.continue_()
            if r.method == "POST" and u.path == API + "launch" and not self.writes:
                self.writes.append(u.path)
                return route.continue_()
        self.failures.append(r.method)
        return route.abort()

    def observe(self, response):
        path = urlsplit(response.url).path
        if path == DIR:
            self.directories.append(response)
        elif path.startswith(PROFILES):
            self.members.append(response)

    def shot(self, name):
        assert not urlsplit(self.p.url).fragment and not self.p.locator("input[type=password]:visible").count()
        self.p.screenshot(path=self.out / f'{self.log["width"]}-{name}.png')

    def press(self, locator):
        locator.tap() if self.log["touch"] else locator.click()

    def source(self):
        assert self.directories[-1].status == 200
        data = self.directories[-1].json()
        validate(data)
        return data

    def transition(self, action):
        count = len(self.directories)
        action()
        expect(button(self.panel, "刷新名册")).to_be_visible(timeout=30000)
        # Returning to the visible list may reuse the directory already loaded.
        self.p.wait_for_timeout(300)
        self.log.setdefault("directoryReadsOnReturn", []).append(len(self.directories) - count)
        assert 0 <= len(self.directories) - count <= 1
        assert self.source() == self.data

    def frozen(self):
        """Run the old file verbatim with a V9 session, including all of its assertions."""
        assert digest(CHECK.read_bytes()) == "78fd01f8eb1035fa6f2e54f6a1d1de3daa8e3a8bde5e55d53fdcc7c53cae8e06"
        old = sys.argv
        try:
            localui.active = self.app, self.p
            sys.argv = [str(CHECK), str(self.app.parent)]
            print("Unmodified ZM-01 check.py with V9 launch", self.log["width"], flush=True)
            runpy.run_path(str(CHECK), run_name="__main__")
        finally:
            localui.active = None
            sys.argv = old
        assert len(self.members) == len(self.directories) == 1
        self.data = self.source()
        self.log["source"] = signature(self.data)
        x, = [m for m in self.data["operators"] if m["name"] == "文件核验员 3"]
        assert self.members[-1].json()["id"] == x["id"]
        self.log["frozenNameCheck"] = dict(digest=digest(CHECK.read_bytes()), thirdIdentity=True)
        self.back("文件核验员 3", "核验员", self.first)
        self.first.fill("")
        expect(button(self.panel, "总架构师")).to_be_visible()
        self.p.keyboard.press("Escape")
        expect(button(self.p, "菜单与对话")).to_be_focused()
        self.press(button(self.p, "菜单与对话"))
        self.transition(lambda: self.press(button(self.p, "成员名册")))
        expect(self.first).to_be_in_viewport()
        self.log["input"] = self.fields.aria_snapshot() if self.fields.count() == 1 else [
            box.aria_snapshot() for box in self.fields.all()]
        self.shot("start")

    def rows(self):
        groups = {}
        for k, title in GROUP.items():
            group = self.panel.get_by_role("region", name=title, exact=True)
            groups[k] = group.get_by_role("button").evaluate_all("""els=>els.filter(el=>
                !el.closest('h3') && el.getClientRects().length).map(el=>({
                  name:el.innerText.split('\\n')[0].trim(), text:el.innerText,
                  overflow:[el,...el.querySelectorAll('*')].some(n=>
                     n.clientWidth>0 && (n.scrollWidth>n.clientWidth+1 || n.scrollHeight>n.clientHeight+1))
                }))""")
        return groups

    def actual(self):
        return {k: [x["name"] for x in rows] for k, rows in self.rows().items()}

    def query(self, field, kind, text, *, composition=False):
        previous = self.actual()
        start = len(self.requests)
        field.focus()
        if composition:
            field.dispatch_event("compositionstart")
            field.fill("fuhe" if kind == "purpose" else "he")
            self.p.wait_for_timeout(400)
            assert self.actual() == previous
        field.fill(text)
        if composition:
            field.dispatch_event("compositionend")
        self.p.wait_for_timeout(550)
        expect(field).to_have_value(text)
        observed = self.rows()
        actual = {k: [r["name"] for r in observed[k]] for k in GROUP}
        expected = names(self.data, kind, text)
        event = dict(kind=kind, text=text, actual=actual, composition=composition)
        self.queries.append(event)
        if actual != expected:
            self.errors.append(dict(reason="result mismatch", query=text, expected=expected, kind=kind))
        assert self.panel.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        assert self.p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if not any(actual.values()):
            status = self.panel.get_by_role("status")
            expect(status).to_be_visible()
            event["status"] = status.inner_text()
            assert re.search("没有|未找到|无匹配|找不到|未匹配", event["status"])
        if text == "" and kind == "name":
            self.log["roster"] = observed
        absent, clipped = [], []
        for k, rows in observed.items():
            for row in rows:
                member, = [x for x in self.data[k] if x["name"] == row["name"]]
                if member["purpose"] not in row["text"]:
                    absent.append(row["name"])
                if row["overflow"]:
                    clipped.append(row["name"])
        if absent and not text:
            if not self.log.get("missingPurpose"):
                self.log["missingPurpose"] = absent
                self.errors.append(dict(reason="responsibilities absent", count=len(absent)))
        if absent and text and kind == "purpose":
            self.errors.append(dict(reason="responsibility absent in results", query=text, names=absent))
        if clipped:
            self.errors.append(dict(reason="row overflow", names=clipped, query=text))
        event["duringFilter"] = self.requests[start:]
        assert not any(path == DIR or path.startswith(PROFILES) for path in event["duringFilter"])
        return actual == expected

    def back(self, name, text, field):
        self.transition(lambda: self.press(button(self.p, "返回成员名册")))
        expect(field).to_have_value(text)
        expect(button(self.panel, name)).to_be_focused()

    def profile(self, name, field, text, kind):
        group, member = next((g, x) for g in GROUP for x in self.data[g] if x["name"] == name)
        target = button(self.panel, name)
        expected = self.actual()
        with self.p.expect_response("**" + PROFILES + "*") as event:
            self.press(target)
        assert event.value.status == 200
        account = event.value.json()
        assert account["id"] == identity(group, member) and account["name"] == name
        panel = self.p.get_by_role("region", name="成员档案", exact=True)
        expect(panel.get_by_role("heading", name=name, exact=True)).to_be_visible()
        expect(panel).to_contain_text(member["purpose"])
        if kind == "purpose" and name == "文件核验员 3":
            self.shot("identity")
        item = dict(name=name, query=text, group=group, identitySource="founder" if group=="seats" else "id",
                    profileMatched=True, kind=kind, purpose=member["purpose"])
        self.profiles.append(item)
        self.back(name, text, field)
        assert self.actual() == expected
        item["focusAndRowsRestored"] = True

    def duties(self):
        fields = [field for field in self.fields.all() if field.is_visible() and field.is_editable()]
        for field in fields:
            if "职责" in field.aria_snapshot() or "职责" in (field.get_attribute("placeholder") or ""):
                return field
        for role in ("button", "tab", "radio", "checkbox"):
            controls = self.panel.get_by_role(role, name=re.compile("职责"))
            if controls.count() == 1 and controls.is_visible():
                self.log["mode"] = controls.aria_snapshot()
                self.press(controls)
                return self.first
        return self.first

    def exercise(self):
        self.frozen()
        assert self.query(self.first, "name", "")
        for text in ("一席", "核验员", "总", "椰林降雪", ""):
            assert self.query(self.first, "name", text, composition=(text=="核验员"))
            if text == "总":
                for name in ("总架构师", "Muse（总指挥）", "项目汇总负责人"):
                    self.profile(name, self.first, text, "name")
        field = self.duties()
        self.log["responsibilityInput"] = field.aria_snapshot()
        for text, hits in PHRASES.items():
            ok = self.query(field, "purpose", text, composition=(text == "复核"))
            if text in ("复核", "授权项目"):
                self.shot("cross" if text=="复核" else "numbered")
            if ok and text in ("统一架构", "验收", "复核", "授权项目"):
                for name in hits:
                    self.profile(name, field, text, "purpose")
        self.query(field, "purpose", "")
        self.log["reads"] = dict(directory=len(self.directories), profile=len(self.members))
        assert self.writes == [API + "launch"] and not self.failures
        assert all(x["receipts"]==0 for x in self.source()["operators"])
        self.log["operatorReceipts"] = 0
        print(self.log["width"], self.log["reads"], len(self.errors), "observed discrepancies", flush=True)


def run(app, out, revision, package):
    assert not sys.flags.optimize
    os.umask(0o077)
    out.mkdir(mode=0o700)
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == package
    with ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            if not entry.is_dir():
                assert (app.parent.parent / entry.filename).read_bytes() == bundle.read(entry)
    wish = digest((HERE / "wish.txt").read_bytes())
    assert wish == "b67019e602f21c79598bd22d0a82d03d96db00a231fd3e87d26e7ced91b43dd1"
    result = dict(revision=revision, package=package, wish=wish, criteria=digest((HERE/"criteria.md").read_bytes()),
                  sessions=[])
    try:
        with sync_playwright() as pw:
            for width, height in ((1280,844), (320,568)):
                row = dict(width=width, height=height, touch=width<800)
                result["sessions"].append(row)
                with TemporaryDirectory(dir="/tmp", prefix="zm11-") as tmp:
                    home = Path(tmp)
                    data = home/"data/zhan/personal"
                    env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=tmp, TMPDIR=tmp)
                    def cli(*parts):
                        r = subprocess.run([sys.executable, "-IB", app, *parts], env=env, cwd=home,
                                           capture_output=True, timeout=150)
                        assert r.returncode == 0
                        return json.loads(r.stdout)
                    assert cli("check")["revision"] == revision
                    browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                                 args=["--disable-background-networking"])
                    result["chromium"] = browser.version
                    try:
                        with desktop(app, home, row, cold=False) as url:
                            p = browser.new_page(viewport=dict(width=width,height=height), service_workers="block",
                                                 is_mobile=row["touch"], has_touch=row["touch"])
                            inspect = Inspection(app, p, url, row, out)
                            try:
                                row["before"] = cli("orders", "--data", data)
                                assert row["before"] == dict(personalSpace="discussion-only", limit=0, goals=[])
                                inspect.exercise()
                            except Exception:
                                if not p.is_closed() and not urlsplit(p.url).fragment:
                                    row["diagnosis"] = p.locator("body").inner_text().splitlines()
                                raise
                            finally:
                                p.close()
                    finally:
                        browser.close()
                    assert row["exit"] == 0
                    row["after"] = cli("orders", "--data", data)
                    assert row["before"] == row["after"] and not (data/"work").exists()
                    assert not list((data/"desk/goals").iterdir())
                    assert row["source"] == result["sessions"][0]["source"]
                    if revision != ORIGINAL:
                        baseline = json.loads((HERE/"baseline/result.json").read_bytes())
                        assert baseline["revision"] == ORIGINAL and baseline["package"] == ARCHIVE
                        assert row["source"] == baseline["sessions"][0]["source"]
    except Exception as exc:
        result["interrupted"] = type(exc).__name__
        raise
    finally:
        name = "partial.json" if "interrupted" in result else "result.json"
        (out/name).write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    if any(row["defects"] for row in result["sessions"]):
        print("Displayed roster does not meet ZM-11. See result.json.", flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("revision")
    parser.add_argument("package")
    args = parser.parse_args()
    run(args.app.resolve(), args.out, args.revision, args.package)
