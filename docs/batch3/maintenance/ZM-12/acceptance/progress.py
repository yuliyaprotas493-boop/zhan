"""Real installed Chromium, one disposable ordinary project. Never issue a review decision."""
import argparse
import faulthandler
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "scripts"))
from test_zhan_personal_start import desktop
from test_zhan_personal_intake import OLD, GOAL, FILES, choose_from_page, button, shot
from test_zhan_project_switch import API, SHELF, CREATE, BACK, NAME, LocalPage
from test_zhan_project_kit import sha, wait_for

BASE = "9ea2f2665c4bcb43d04f003e8775f49b590926c9"
PACKAGE = "ffe97495d1d8d5eaeb97fb98ec5a0567b73ea69bc377203dd084615920ce526f"
FOLLOW = SHELF + "/follow-ups"
PROGRESS = "view=progress"
CHANGED = "后续想法：订单帮助还要增加退款时限，不要直接办理。"
AFTER = {k: v.replace("已返还", "已退款") for k, v in FILES.items()}
STAGES = ("author", "submitted", "review")


def hashes(material):
    return {k: sha(v.encode()) for k, v in material.items()}


def files(root):
    return {f.relative_to(root).as_posix(): sha(f.read_bytes()) for f in root.rglob("*") if f.is_file()}


class Watch(LocalPage):
    def __init__(self, p, link):
        self.progress = []
        self.calls = []
        self.pausing = None
        self.offline = False
        self.misses = 0
        self.actions = []
        self.detail = []
        super().__init__(p, link)

    def guard(self, route):
        req = route.request
        u = urlsplit(req.url)
        if u.netloc == self.origin and u.scheme == "http" and not u.fragment:
            if u.path == FOLLOW and u.query in ("", PROGRESS) and req.method == "GET":
                if self.offline:
                    self.misses += 1
                    return route.abort("internetdisconnected")
                return route.continue_()
            if self.pausing == u.path and req.method == "POST" and not u.query:
                if req.post_data_json.get("action") == "pause":
                    self.pausing = None
                    self.posts.append("pause")
                    return route.continue_()
        return super().guard(route)

    def observe(self, res):
        u = urlsplit(res.url)
        if res.request.method == "POST":
            path = u.path
            if path.startswith(API + "personal-intake/"):
                path = API + "personal-intake/selected"
            if path.startswith(API + "deliberations/"):
                path = API + "deliberations/events"
            self.actions.append([path, res.status])
        if u.path == FOLLOW:
            self.progress.append(res)
        if res.request.method == "GET" and u.path == API + "workspaces" and res.ok:
            self.calls.append(res)
        if res.request.method == "GET" and re.fullmatch(API + r"workspaces/g-[a-f0-9]{10}", u.path):
            self.detail.append(res)

    def note(self, view, gid, *, changed=False):
        res = self.progress[-1]
        assert res.ok
        raw = res.json()
        assert set(raw) == {"items", "blocked"} and raw["blocked"] == 0
        item, = raw["items"]
        assert item["id"] == view["id"] and item["title"] == NAME
        assert item["changed"] == changed and re.fullmatch("[a-f0-9]{64}", item["link"])
        self.minimal(raw, gid)
        return item

    @staticmethod
    def minimal(raw, gid):
        serialized = json.dumps(raw, ensure_ascii=False)
        assert all(value not in serialized for value in
                   [OLD, GOAL.splitlines()[0], CHANGED, gid, *FILES, *FILES.values(), *AFTER.values(),
                    "fixture-engineer", "fixture-reviewer", "public_key", "signature", "summary", "proof"])
        for item in raw["items"]:
            assert not set(item).intersection({"goal", "goalId", "files", "proof", "text", "steps", "order",
                                               "engineer", "reviewer", "source", "path", "original"})

    def read_modes(self, gid):
        result = {}
        for name, suffix in (("default", ""), ("requested", "?" + PROGRESS)):
            assert re.fullmatch("127[.]0[.]0[.]1:[0-9]{1,5}", self.origin)
            assert urlsplit(self.page.url).netloc == self.origin
            url = "http://" + self.origin + FOLLOW + suffix
            response = self.page.request.get(url, timeout=18000, max_redirects=0)
            print("Explicit", name, response.status, flush=True)
            r = result[name] = dict(status=response.status)
            if response.ok:
                body = response.json()
                self.minimal(body, gid)
                r["fields"] = [sorted(i) for i in body["items"]]
                r["phases"] = [i["phase"] for i in body["items"]]
                r["blocked"] = body["blocked"]
        return result


@contextmanager
def launch(app, home, browser, row, out):
    with desktop(app, home, row, cold=False, default_data=True) as link:
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True,
                                service_workers="block", timezone_id="Asia/Shanghai")
        try:
            w = Watch(page, link)
            row["posts"] = w.actions
            yield w
            assert not w.failures
        except Exception:
            if not page.is_closed() and not urlsplit(page.url).fragment:
                row["diagnosis"] = page.locator("body").inner_text().splitlines()
                page.screenshot(path=out / "interrupted.png")
            raise
        finally:
            page.close()
    assert row["exit"] == 0 and not browser.contexts


def register(w, source, keys):
    p = w.page
    w.allow.extend(("deliberations", "events", "preview"))
    button(p, "说说我的想法").click()
    p.locator("textarea:visible").fill(OLD)
    button(p, "仅讨论").click()
    expect(p.locator(".discussion")).to_contain_text(OLD, timeout=55000)
    button(p, "修改想法").click()
    p.locator(".wish-editor textarea:visible").fill(GOAL)
    button(p, "按新方向考虑").click()
    expect(p.locator(".discussion")).to_contain_text(GOAL, timeout=55000)
    assert w.posts == ["launch", "deliberations", "events"] and not w.reads
    with p.expect_response("**" + SHELF) as listing:
        button(p.locator(".discussion"), "工程项目").click()
    assert listing.value.json() == dict(items=[], blocked=0)
    button(p, "新建工程").click()
    p.get_by_label("项目名称", exact=True).fill(NAME)
    expect(p.get_by_label("工单上限", exact=True)).to_have_value("1")
    p.get_by_label("选择源码目录", exact=True).set_input_files(source)
    p.get_by_label("工程作者公开身份", exact=True).set_input_files(keys["engineer"])
    p.get_by_label("独审员公开身份", exact=True).set_input_files(keys["reviewer"])
    with p.expect_response("**" + SHELF + "/preview", timeout=120000) as preview:
        button(p, "核对授权范围").click()
    assert preview.value.ok
    view = preview.value.json()
    assert view["orders"] == view["remaining"] == 1
    assert {f["path"]:f["sha256"] for f in view["files"]} == hashes(FILES)
    assert all(view[k] == json.loads(Path(v).read_bytes()) for k, v in keys.items())
    assert w.change(CREATE, "create")["preview"] == view["preview"]
    return view


def back(w):
    p = w.page
    button(p, "返回工作台").click()
    button(p, "菜单与对话").click()
    button(p, "返回个人空间").click()
    w.progress.clear()
    w.reads.clear()
    assert set(w.change(BACK, "return")) == {"session"}
    assert w.posts == ["launch"]
    assert not w.reads


def state(project, stage, cli):
    record = cli("orders", "--data", project)
    only, = record["goals"]
    assert only["goal"] == stage.name and record["limit"] == 1
    assert list(stage.glob("order-*.json")) == [stage / "order-1.json"]
    for name in ("decision-1.json", "acceptance.json", "order-2.json", "trial-2.json", "meta.json"):
        assert not (stage / name).exists()
    return dict(orders=record, facts={p.name:sha(p.read_bytes()) for p in stage.iterdir() if p.is_file()
                                    and (p.name.startswith(("order-", "proposal-", "trial-", "submission-"))
                                    or p.name in ("development-paused", "development-stop.json"))})


def inspect(w, view, project, stage, cli, sample, out, key, changed=False):
    p = w.page
    previous, reads, ops = w.origin, len(w.reads), len(w.actions)
    sample["before"] = state(project, stage, cli)
    if button(p, "返回工作台").is_visible():
        button(p, "返回工作台").click()
    title = CHANGED if changed else GOAL.splitlines()[0]
    card = p.locator(".wish-row").filter(has_text=title)
    expect(card).to_have_count(1, timeout=75000)
    expect(card).to_contain_text(NAME, timeout=75000)
    sample["card"] = card.inner_text().splitlines()
    shot(p, out / f"{key}-card.png")
    if card.get_attribute("aria-expanded") == "false":
        card.click()
    button(p, "查看讨论").click()
    discussion = p.locator(".discussion")
    expect(discussion).to_contain_text(title, timeout=60000)
    region = discussion.get_by_role("region", name=NAME, exact=True)
    expect(button(region, "核对原工程")).to_be_visible(timeout=75000)
    shot(p, out / f"{key}-idea.png")
    sample["details"] = region.inner_text().splitlines()
    sample["status"] = region.get_by_role("status").inner_text()
    print(key, "visible", sample["status"], flush=True)
    current = w.note(view, stage.name, changed=changed)
    sample["view"] = urlsplit(w.progress[-1].url).query or "default"
    sample["phase"] = current["phase"]
    sample["changed"] = current["changed"]
    print(key, "phase", sample["phase"], flush=True)
    if key == "author":
        sample["modes"] = w.read_modes(stage.name)
    assert w.origin == previous and len(w.reads) == reads and len(w.actions) == ops
    sample["applicationFields"] = sorted(current)
    sample["applicationStatus"] = 200
    sample["phaseExtras"] = {k: val for k,val in current.items() if k not in
                             {"id", "topicId", "revision", "link", "title", "changed", "phase"}
                             and isinstance(val, (str, int, bool)) and len(str(val)) < 36}
    sample["after"] = state(project, stage, cli)
    assert sample["before"] == sample["after"]
    print(key, sample["before"]["orders"]["goals"][0]["stage"], sample["card"][-1],
          sample["status"], flush=True)
    return current


def reopen(w, view, stage, region_link, sample):
    p = w.page
    region = p.locator(".discussion").get_by_role("region", name=NAME, exact=True)
    with p.expect_response("**" + SHELF + "/" + view["id"], timeout=120000) as preview:
        button(region, "核对原工程").click()
    assert preview.value.ok
    current = preview.value.json()
    assert current["remaining"] == 0
    assert all(current[k] == view[k] for k in ("id", "title", "files", "orders", "engineer", "reviewer"))
    expect(button(p, "打开原单")).to_be_visible(timeout=60000)
    prev = w.origin
    with p.expect_response(lambda r: r.url.endswith(API+"workspaces") and
                           urlsplit(r.url).netloc != prev and r.ok, timeout=220000) as workspaces:
        with p.expect_response("**" + API + "workspaces/" + stage.name, timeout=220000) as target:
            data = w.change("打开原单", "reopen")
    assert data == dict(id=view["id"], preview=current["preview"], link=region_link)
    info = workspaces.value.json()
    assert info["projectShelf"]["focusGoal"] == target.value.json()["id"] == stage.name
    assert info["development"]["calls"] == 0
    sample["opened"] = dict(focusGoal=stage.name, calls=0, remaining=0)
    dialog = p.get_by_role("dialog", name="详情", exact=True)
    expect(dialog).to_contain_text(GOAL, timeout=65000)
    return dialog


def submit(cli, home, project, stage):
    args = ["--data", project, "--goal", stage.name, "--home", home/"engineer"]
    copy = home/"amended"
    issue = cli("checkout", *args, "--destination", copy)
    assert issue["original"] == GOAL and issue["previous"] is None and issue["round"] == 1
    assert files(copy) == hashes(FILES)
    for f in ("i18n/zh-CN.json", "help.md"):
        (copy/f).write_text(AFTER[f], encoding="utf-8")
    assert files(copy) == hashes(AFTER)
    cli("submit", *args, "--order", issue["order"], "--revision", copy, "--summary", "统一退款文案",
        "--why", "订单页与帮助需要相同说法", "--accept", "核对中英文状态、编号和金额")
    assert not (stage/"trial-1.json").exists()
    return dict(round=issue["round"], originalMatches=True, received=hashes(FILES), submitted=files(copy))


def refresh(w, row):
    p = w.page
    count = len(w.progress)
    start = monotonic()
    until = start + 18
    while len(w.progress) == count and monotonic() < until:
        p.wait_for_timeout(400)
    row["autoRead"] = len(w.progress) > count
    if not row["autoRead"]:
        with p.expect_response(lambda r: urlsplit(r.url).path==FOLLOW, timeout=60000):
            p.reload()
    row["readMs"] = int(1000 * (monotonic() - start))
    p.wait_for_timeout(600)
    row["visibleAfterRead"] = p.locator("body").inner_text().splitlines()


def offline(w, stage, sample, out):
    p = w.page
    previous, ops = w.origin, len(w.actions)
    w.offline = True
    try:
        with p.expect_event("requestfailed", predicate=lambda r: urlsplit(r.url).path == FOLLOW, timeout=60000):
            p.reload()
        p.wait_for_timeout(1000)
        sample["screen"] = p.locator("body").inner_text().splitlines()
        sample["aborted"] = w.misses
        shot(p, out/"offline.png")
        assert w.misses > 0
    finally:
        w.offline = False
    with p.expect_response(lambda r: urlsplit(r.url).path == FOLLOW and r.ok, timeout=60000) as ok:
        p.reload()
    sample["restored"] = ok.value.status
    assert w.origin == previous and len(w.actions) == ops
    assert not (stage / "trial-1.json").exists()


def run_case(app, home, browser, cli, row, out):
    source = home/"source"
    for name, content in FILES.items():
        f = source/name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf8")
    keys = {role:cli("identity", "--role", role, "--member", "fixture-"+role, "--family", "test-"+role,
                     "--home", home/role)["public"] for role in ("engineer","reviewer")}
    with launch(app, home, browser, row["app"], out) as w:
        p = w.page
        view = register(w, source, keys)
        project, = (home/".local/share/zhan").glob("zhan-projects-*/"+view["id"]+"/project")
        assert project.resolve().is_relative_to(home)
        row["initial"] = cli("orders", "--data", project)
        assert row["initial"] == dict(limit=1, goals=[])
        gid = row["goal"] = choose_from_page(p, w.posts, w.allow, out)
        stage = project/"work/goals"/gid
        wait_for(stage/"order-1.json", 110)
        row["order"] = sha((stage/"order-1.json").read_bytes())
        back(w)
        inspect(w, view, project, stage, cli, row["author"], out, "author")
        assert not (stage/"proposal-1.json").exists() and not (stage/"trial-1.json").exists()
        row["candidate"] = submit(cli, home, project, stage)
        refresh(w, row["submitted"])
        inspect(w, view, project, stage, cli, row["submitted"], out, "submitted")
        assert not (stage/"trial-1.json").exists()
        row["offline"] = {}
        offline(w, stage, row["offline"], out)
        row["restored"] = {}
        item = inspect(w, view, project, stage, cli, row["restored"], out, "restored")
        assert not (stage/"trial-1.json").exists()
        dialog = reopen(w, view, stage, item["link"], row["restored"])
        wait_for(stage/"trial-1.json", 150)
        ref = json.loads((stage/"trial-1.json").read_bytes())
        assert re.fullmatch("[0-9a-f]{64}", ref)
        issued = project / "work/private/trial-requests" / (ref+".json")
        assert issued.resolve().is_relative_to(home)
        trial = json.loads(issued.read_bytes())
        assert not issued.with_suffix(".decision").exists()
        assert trial["original"] == GOAL and trial["goal"] == gid
        assert trial["outputs"] == {"candidate/"+k:sha(v.encode()) for k, v in AFTER.items() if FILES[k]!=v}
        row["trial"] = sha((stage/"trial-1.json").read_bytes())
        row["trialMatches"] = True
        row["reviewTask"] = dialog.inner_text().splitlines()
        back(w)
        item = inspect(w, view, project, stage, cli, row["review"], out, "review")
        dialog = reopen(w, view, stage, item["link"], row["review"])
        pause = button(dialog, "暂停派工")
        expect(pause).to_be_visible(timeout=45000)
        path = API+"workspaces/"+gid+"/action"
        w.pausing = path
        with p.expect_response("**" + path, timeout=75000) as response:
            pause.click()
        assert response.value.ok and w.pausing is None
        wait_for(stage/"development-paused", 60)
        back(w)
        row["pause"] = {}
        inspect(w, view, project, stage, cli, row["pause"], out, "pause")
        assert (stage/"development-paused").exists()
        w.allow.append("events")
        button(p, "修改想法").click()
        p.locator(".wish-editor textarea:visible").fill(CHANGED)
        button(p, "按新方向考虑").click()
        expect(p.locator(".discussion")).to_contain_text(CHANGED, timeout=60000)
        row["changed"] = {}
        refresh(w, row["changed"])
        inspect(w, view, project, stage, cli, row["changed"], out, "old", changed=True)
        row["lastOrders"] = state(project, stage, cli)
        marker = project/"work/DEVELOPMENT_REVOKED"
        marker.touch(exist_ok=False)
        row["revoked"] = {}
        refresh(w, row["revoked"])
        response = w.progress[-1]
        assert response.ok and response.json() == dict(items=[],blocked=1)
        row["revoked"]["result"] = response.json()
        expect(button(p, "核对原工程")).to_have_count(0, timeout=30000)
        shot(p, out/"revoked.png")
        assert marker.is_file() and (stage/"development-paused").is_file()
    assert not issued.with_suffix(".decision").exists()
    assert files(source) == hashes(FILES) == files(project/"samples")
    assert not (stage/"decision-1.json").exists() and not (stage/"acceptance.json").exists()
    assert row["order"] == sha((stage/"order-1.json").read_bytes())
    assert row["trial"] == sha((stage/"trial-1.json").read_bytes())
    assert not list(stage.glob("order-2.json"))
    row.update(sourcesIntact=True, reviewDecision=False, userAccepted=False)
    row["distinctCards"] = len({tuple(row[k]["card"]) for k in STAGES})
    row["distinctStatuses"] = len({row[k]["status"] for k in STAGES})


def run(app, out, revision, package):
    assert not sys.flags.optimize
    os.umask(0o077)
    out.mkdir(mode=0o700)
    archive, = app.parent.parent.glob("*.zip")
    assert sha(archive.read_bytes()) == package
    with ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            if not entry.is_dir():
                assert (app.parent.parent / entry.filename).read_bytes() == bundle.read(entry)
    row = dict(package=package, revision=revision, criteria=sha((HERE/"criteria.md").read_bytes()), app={},
               author={}, submitted={}, review={}, title=NAME, wish=GOAL)
    with TemporaryDirectory(dir="/tmp", prefix="zm12-independent-") as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=tmp, TMPDIR=tmp)
        def cli(*parts):
            assert parts[0] in {"check", "identity", "orders", "checkout", "submit"}
            r = subprocess.run([sys.executable, "-IB", app, *parts], env=env, cwd=home,
                               capture_output=True, timeout=150)
            assert r.returncode == 0, (parts[0], r.returncode)
            return json.loads(r.stdout)
        assert cli("check")["revision"] == revision
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["chromium"] = browser.version
        try:
            run_case(app, home, browser, cli, row, out)
        except Exception as error:
            row["interrupted"] = type(error).__name__
            raise
        finally:
            browser.close()
            name = "partial.json" if "interrupted" in row else "result.json"
            (out/name).write_text(json.dumps(row, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    if row["distinctCards"] < 3 or row["distinctStatuses"] < 3:
        print("Three distinct underlying checkpoints are not distinguishable in the personal UI.", flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("revision", nargs="?", default=BASE)
    parser.add_argument("package", nargs="?", default=PACKAGE)
    args = parser.parse_args()
    faulthandler.dump_traceback_later(900)
    run(args.app.resolve(), args.out, args.revision, args.package)
