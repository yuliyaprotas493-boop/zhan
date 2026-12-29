"""ZM-10. Installed UI and disposable public documents only. No owner acceptance."""
import argparse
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
from test_zhan_project_switch import API, BACK, CREATE, RESTART, SHELF, LocalPage, button, session

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "docs/batch3/maintenance/ZM-10/acceptance"
sys.path.insert(0, str(HERE.parents[1] / "ZM-06/acceptance"))
from candidate import read_report
from cases import Case, compare, digest

SPEC = json.loads((HERE / "materials.json").read_bytes())


def materials():
    old, new = SPEC["before"].encode(), SPEC["after"].encode()
    originals, expected, matches = {}, {}, {}
    for name, meta in SPEC["files"].items():
        raw = subprocess.check_output(["git", "show", SPEC["revision"] + ":" + meta["path"]], cwd=ROOT)
        assert digest(raw) == meta["original"] and len(raw) == meta["size"]
        assert raw.count(old) == len(meta["offsets"])
        result = raw
        for i in reversed(meta["offsets"]):
            assert raw[i:i + len(old)] == old and raw[:i].count(b"\n") == 10
            result = result[:i] + new + result[i + len(old):]
        assert digest(result) == meta["expected"] and len(result) == meta["sizeAfter"]
        originals[name], expected[name] = raw, result
        if meta["offsets"]:
            matches[name] = len(meta["offsets"])
    assert matches == {"README.md": 1}
    return Case(SPEC["title"], SPEC["wish"], originals, expected, matches)


class Steps:
    """Log actual successful UI actions. Never capture launch, intake or preview credentials."""
    def __init__(self, w, row):
        self.w = w
        self.p = w.page
        self.row = row
        self.log = row["actions"] = {}
        self.posts = row["postResponsesAfterLaunch"] = []
        self.p.on("response", self.observe)

    def observe(self, response):
        if response.request.method == "POST":
            path = urlsplit(response.url).path
            if path.startswith(API + "personal-intake/"):
                path = API + "personal-intake/selected"
            self.posts.append([path, response.status])

    def record(self, group, label, kind):
        self.log.setdefault(group, []).append(dict(label=label, kind=kind))

    def click(self, group, label, control=None, *, confirm=False):
        target = control if control is not None else button(self.p, label)
        target.click(timeout=60000)
        self.record(group, label, "confirm" if confirm else "click")

    def change(self, group, label, operation):
        value = self.w.change(label, operation)
        self.record(group, label, "confirm")
        return value

    def totals(self):
        self.row["counts"] = {
            key: dict(clicks=sum(a["kind"] in ("click", "confirm") for a in steps),
                      confirmations=sum(a["kind"] == "confirm" for a in steps))
            for key, steps in self.log.items()
        }


def return_personal(steps, group):
    steps.click(group, "菜单与对话")
    steps.click(group, "返回个人空间")
    assert set(steps.change(group, BACK, "return")) == {"session"}


def register(steps, home, case, cli):
    w, p, row = steps.w, steps.p, steps.row
    source = home / "source"
    case.prepare(source)
    steps.click("register", "工程项目")
    steps.click("register", "新建工程")
    w.allow.extend(("programs", "preview"))
    steps.click("register", "本机文字修订")
    p.get_by_label("项目名称", exact=True).fill(case.title)
    steps.record("register", case.title, "type")
    expect(p.get_by_label("工单上限", exact=True)).to_have_value("1")
    p.get_by_label("选择文本目录", exact=True).set_input_files(source)
    steps.record("register", "选择文本目录", "select-directory")
    with p.expect_response("**" + SHELF + "/preview", timeout=150000) as preview:
        steps.click("register", "核对授权范围")
    assert preview.value.ok
    view = preview.value.json()
    assert view["orders"] == view["remaining"] == 1 and view["title"] == case.title
    assert view["engineer"]["member"] == "local-text-editor"
    assert view["reviewer"]["member"] == "local-text-auditor"
    assert view["engineer"]["public_key"] != view["reviewer"]["public_key"]
    assert {f["path"]: f["sha256"] for f in view["files"]} == case.report()["sources"]
    expect(button(p, CREATE)).to_be_visible(timeout=60000)
    row["authorization"] = p.get_by_role("dialog", name="核对授权范围").inner_text().splitlines()
    assert steps.change("register", CREATE, "create")["preview"] == view["preview"]
    project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
    assert project.resolve().is_relative_to(home)
    return_personal(steps, "register")
    row["beforeIdea"] = cli("orders", "--data", project)
    assert row["beforeIdea"] == dict(limit=1, goals=[])
    return view, project


def note(steps, case, project, cli):
    w, p, row = steps.w, steps.p, steps.row
    steps.click("save", "说说我的想法")
    p.locator("textarea:visible").fill(case.wish)
    steps.record("save", case.wish, "type")
    w.allow.append("deliberations")
    with p.expect_response("**" + API + "deliberations", timeout=90000) as saved:
        steps.click("save", "仅讨论")
    assert saved.value.ok and saved.value.json()["actionAllowed"] is False
    discussion = p.locator(".discussion")
    expect(discussion).to_contain_text(case.wish, timeout=60000)
    expect(button(discussion, "工程项目")).to_be_visible()
    row["justSaved"] = discussion.inner_text().splitlines()
    row["justSavedButtons"] = discussion.get_by_role("button").all_inner_texts()
    steps.click("revisit", "返回工作台")
    card = p.locator(".mv9-task-section .wish-row").filter(has_text=case.wish)
    expect(card).to_have_count(1, timeout=60000)
    expect(p.get_by_text("还在考虑（1）", exact=True).first.or_(
        p.locator(".mv9-section-label").filter(has_text="还在考虑")).first).to_be_visible(timeout=60000)
    row["personal"] = p.locator("body").inner_text().splitlines()
    if card.get_attribute("aria-expanded") == "false":
        steps.click("revisit", case.wish, card)
    steps.click("revisit", "查看讨论")
    expect(discussion).to_contain_text(case.wish, timeout=60000)
    expect(button(discussion, "工程项目")).to_be_visible()
    assert w.posts == ["launch", "deliberations"]
    row["beforeDispatch"] = cli("orders", "--data", project)
    assert row["beforeDispatch"] == row["beforeIdea"]
    row["discussion"] = discussion.inner_text().splitlines()
    row["buttons"] = discussion.get_by_role("button").all_inner_texts()
    return discussion


def old_route(steps, view, project, case):
    w, p, row = steps.w, steps.p, steps.row
    discussion = p.locator(".discussion")
    for visible in (row["justSaved"], row["discussion"]):
        assert case.wish in visible and case.title not in "\n".join(visible)
        assert "工程项目" in visible and "交办这句话" not in visible
    assert row["buttons"] == row["justSavedButtons"]
    with p.expect_response("**" + SHELF, timeout=120000) as shelf:
        steps.click("dispatch", "工程项目", button(discussion, "工程项目"))
    item, = shelf.value.json()["items"]
    assert item["id"] == view["id"]
    expect(button(p, case.title)).to_be_visible(timeout=60000)
    row["projects"] = p.get_by_role("dialog", name="工程项目").inner_text().splitlines()
    with p.expect_response("**" + SHELF + "/" + view["id"], timeout=120000) as review:
        steps.click("dispatch", case.title)
    current = review.value.json()
    assert current["remaining"] == 1
    assert all(view[k] == current[k] for k in ("id", "title", "engineer", "reviewer", "files", "orders"))
    expect(button(p, RESTART)).to_be_visible()
    row["projectReview"] = p.get_by_role("dialog", name="核对授权范围").inner_text().splitlines()
    assert steps.change("dispatch", RESTART, "reopen") == dict(id=view["id"], preview=current["preview"])
    expect(button(p, "从个人空间选择")).to_be_visible(timeout=60000)
    row["projectHome"] = p.locator("body").inner_text().splitlines()
    assert case.wish not in "\n".join(row["projectHome"])
    with p.expect_response("**" + API + "personal-intake", timeout=90000) as listing:
        steps.click("dispatch", "从个人空间选择")
    entry, = listing.value.json()["items"]
    assert "goalId" not in entry and entry["title"] == case.wish
    ref = entry["ref"]
    assert re.fullmatch("[a-f0-9]{64}", ref)
    endpoint = "**" + API + "personal-intake/" + ref
    dialog = p.get_by_role("dialog", name="从个人空间选择")
    choice = dialog.get_by_role("button", name=entry["title"], exact=True)
    expect(choice).to_be_visible()
    row["picker"] = dialog.inner_text().splitlines()
    with p.expect_response(endpoint, timeout=90000) as preview:
        steps.click("dispatch", entry["title"], choice)
    assert preview.value.ok
    body = preview.value.json()
    assert body["text"] == case.wish and sorted(body["paths"]) == sorted(case.originals)
    assert "goalId" not in body and body["remaining"] == 1
    assert body["textPlan"] == dict(before=SPEC["before"], after=SPEC["after"], matches=case.matches)
    expect(button(p, "交办这句话")).to_be_visible()
    row["confirmation"] = dialog.inner_text().splitlines()
    row["plan"] = body["textPlan"]
    assert not list((project / "work/goals").glob("g-*"))
    assert w.posts == ["launch"]
    w.allow.append(ref)
    with p.expect_response(endpoint, timeout=120000) as sent:
        steps.click("dispatch", "交办这句话", confirm=True)
    assert sent.value.ok and sent.value.request.post_data_json == {"preview": body["preview"]}
    gid = sent.value.json()["id"]
    assert re.fullmatch("g-[a-f0-9]{10}", gid) and w.posts == ["launch", ref]
    row["goal"] = gid
    row["reselected"] = True
    print("Order sent", gid, len(row["actions"]["dispatch"]), "clicks", flush=True)
    return gid


def downloads(steps, home):
    w, p, row = steps.w, steps.p, steps.row
    task = p.get_by_role("dialog", name="详情", exact=True)
    row["delivery"] = task.inner_text().splitlines()
    assert "没有模型调用或外部费用" in task.inner_text()
    w.allow.extend(("trial-copy", "archive", "proof"))
    for name, label in (("trial.zip", "下载完整试用副本"), ("changes.zip", "下载修改前后文件"),
                        ("proof.zip", "下载独审核对包")):
        if name == "proof.zip":
            steps.click("evidence", "查看独审依据", task.get_by_text("查看独审依据", exact=True).first)
        with p.expect_download(timeout=150000) as dl:
            steps.click("evidence", label, button(task, label))
        dl.value.save_as(home / name)
    row["downloads"] = {name: digest((home / name).read_bytes())
                        for name in ("trial.zip", "changes.zip", "proof.zip")}


def wait_for_delivery(steps, case, stage):
    p, row = steps.p, steps.row
    start = monotonic()
    task = p.get_by_role("dialog", name="详情", exact=True)
    expect(task).to_contain_text(case.wish, timeout=90000)
    row["issued"] = task.inner_text().splitlines()
    report = stage / "verification-report.json"
    while monotonic() - start < 540:
        if report.exists() and json.loads(report.read_bytes())["verdict"] != "PENDING":
            break
        p.wait_for_timeout(1000)
    result = json.loads(report.read_bytes())
    assert result["verdict"] == "PASS" and all(result[k] is True for k in
           ("automaticDeliveryCheck", "task_passed", "integrity_passed"))
    row["reportMs"] = round(1000 * (monotonic() - start))
    end = monotonic() + 45
    while not button(task, "下载完整试用副本").is_visible() and monotonic() < end:
        p.wait_for_timeout(500)
    if not button(task, "下载完整试用副本").is_visible():
        row["beforeRefresh"] = p.locator("body").inner_text().splitlines()
        p.reload()
        steps.record("result", "刷新页面", "refresh")
        steps.click("result", "任务卡片", p.locator('[data-card-id="live-ws-' + stage.name + '"]').first)
        steps.click("result", "查看交付")
    expect(button(task, "下载完整试用副本")).to_be_visible(timeout=60000)
    expect(button(task, "签收本次交付")).to_be_visible(timeout=60000)
    row["visibleMs"] = round(1000 * (monotonic() - start))
    print("Actual delivery visible", row["visibleMs"], "ms", flush=True)


def verify(steps, home, cli, project, view, case):
    row = steps.row
    gid = row["goal"]
    stage = project / "work/goals" / gid
    row["end"] = cli("orders", "--data", project)
    assert row["end"] == dict(limit=1, goals=[dict(goal=gid, stage="completed")])
    assert sorted(stage.glob("order-*.json")) == [stage / "order-1.json"]
    reviewer = home / "reviewer-public.json"
    reviewer.write_text(json.dumps(view["reviewer"]))
    result = cli("verify", "--packet", home / "proof.zip", "--reviewer", reviewer)
    assert result["goal"] == gid and result["package"] == row["downloads"]["changes.zip"]
    assert result["trial"] == json.loads((stage / "trial-1.json").read_bytes())
    row["report"] = read_report(home / "proof.zip", gid, case, view, row)
    compare(case, home / "trial.zip", row["report"])
    with ZipFile(home / "proof.zip") as z:
        assert "modelReview" not in json.loads(z.read("evidence.json"))
    for root in (home / "source", project / "samples", project.parent / "reference/samples"):
        case.check_tree(root)
    assert not (stage / "acceptance.json").exists()
    assert not list((project / "work/private/reuse-requests").glob("*.json"))
    row.update(ownerAccepted=False, sourcesIntact=True, trialEqual=True)


def baseline(app, home, browser, cli, case, row):
    with session(app, home, browser, 1280, row["application"], home, watcher=LocalPage) as w:
        steps = Steps(w, row)
        try:
            view, project = register(steps, home, case, cli)
            note(steps, case, project, cli)
            gid = old_route(steps, view, project, case)
            wait_for_delivery(steps, case, project / "work/goals" / gid)
            downloads(steps, home)
            steps.click("association", "返回工作台")
            return_personal(steps, "association")
            linked = w.page.locator(".wish-row").filter(has_text=case.wish)
            expect(linked).to_contain_text(case.title, timeout=90000)
            expect(linked).to_contain_text("有回件", timeout=60000)
            row["linked"] = w.page.locator("body").inner_text().splitlines()
            assert w.posts == ["launch"]
        except Exception:
            if not w.page.is_closed() and "#" not in w.page.url:
                row["screen"] = w.page.locator("body").inner_text().splitlines()
            raise
        finally:
            steps.totals()
    verify(steps, home, cli, project, view, case)


def run(app, out, revision, sha256, scenario):
    if sys.flags.optimize:
        raise RuntimeError("Enable assertions")
    os.umask(0o077)
    if out.exists() or out.with_suffix(".partial.json").exists():
        raise FileExistsError(out)
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == sha256
    with ZipFile(archive) as z:
        for member in z.infolist():
            if not member.is_dir():
                assert (app.parent.parent / member.filename).read_bytes() == z.read(member)
    case = materials()
    if revision == SPEC["revision"]:
        assert (app.parent / "README.md").read_bytes() == case.originals["README.md"]
    row = dict(package=sha256, manifest=digest((app.parent / "manifest.json").read_bytes()),
               materials=digest((HERE / "materials.json").read_bytes()), application={}, liveDispatch=False)
    with TemporaryDirectory(prefix="zhan-idea-qa-", dir="/tmp") as tmp, sync_playwright() as pw:
        home = Path(tmp)
        assert not list(home.iterdir())
        env = dict(HOME=tmp, TMPDIR=tmp, PATH=os.defpath, LANG="C.UTF-8")

        def cli(*options):
            r = subprocess.run([sys.executable, "-IB", app, *options], cwd=home, env=env,
                               capture_output=True, timeout=180)
            assert r.returncode == 0, (options[0], r.returncode)
            return json.loads(r.stdout)

        row["revision"] = cli("check")["revision"]
        assert row["revision"] == revision
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["browser"] = browser.version
        try:
            scenario(app, home, browser, cli, case, row)
        except Exception as exc:
            row["interrupted"] = type(exc).__name__
            with out.with_suffix(".partial.json").open("x", encoding="utf-8") as fp:
                json.dump(row, fp, ensure_ascii=False, indent=2)
                fp.write("\n")
            raise
        finally:
            browser.close()
    with out.open("x", encoding="utf-8") as fp:
        json.dump(row, fp, ensure_ascii=False, indent=2)
        fp.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.app.resolve(), args.out, SPEC["revision"], SPEC["archive"], baseline)
