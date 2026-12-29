"""ZM-08 candidate. Fresh local commissioning, in-place follow-up, then a cold restart."""
import argparse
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

from test_zhan_idea_followup_qa import (API, HERE, SHELF, button, compare, continue_work, create,
                                       digest, materials, read_report, select_idea)
from test_zhan_project_switch import LocalPage, desktop

BASE = json.loads((HERE / "baseline-de129cf7.json").read_bytes())
FOLLOW = SHELF + "/follow-ups"
ACTIVE = re.compile("办理中|待处理")
READY = "有回件，请打开原单核对"


class PersonalPage(LocalPage):
    """Track only the additional local read separately from explicit shelf or intake requests."""

    def __init__(self, page, link):
        self.follow = []
        super().__init__(page, link)

    def guard(self, route):
        req = route.request
        url = urlsplit(req.url)
        if (url.path == FOLLOW and req.method == "GET" and url.scheme == "http"
                and url.netloc == self.origin and not url.query and not url.fragment):
            return route.continue_()
        return super().guard(route)

    def observe(self, response):
        super().observe(response)
        if urlsplit(response.url).path == FOLLOW:
            self.follow.append(response)


@contextmanager
def session(app, home, browser, row):
    with desktop(app, home, row, cold=False, default_data=True) as link:
        p = browser.new_page(viewport=dict(width=1280, height=844), service_workers="block")
        try:
            w = PersonalPage(p, link)
            yield w
            assert not w.failures
        except Exception:
            if not p.is_closed() and "#" not in p.url:
                row["screen"] = p.locator("body").inner_text().splitlines()
            raise
        finally:
            p.close()
    assert row["exit"] == 0


def follow_item(response, view):
    assert response.ok
    data = response.json()
    assert set(data) == {"items", "blocked"} and data["blocked"] == 0
    item, = data["items"]
    assert set(item) == {"topicId", "revision", "id", "title", "changed", "phase", "link"}
    assert item["id"] == view["id"] and item["title"] == view["title"]
    assert item["changed"] is False and item["phase"] in {"queued", "working", "returned"}
    assert re.fullmatch("[a-f0-9]{64}", item["link"])
    return item


def idea(w, case, sample, status):
    p = w.page
    section = p.locator(".mv9-task-section").filter(has_text="已交办（1）")
    card = section.locator(".wish-row").filter(has_text=case.wish)
    expect(card).to_contain_text(case.title, timeout=60000)
    expect(card).to_contain_text(status, timeout=60000)
    sample["home"] = p.locator("body").inner_text().splitlines()
    assert "还在考虑（1）" not in sample["home"]
    if card.get_attribute("aria-expanded") == "false":
        card.click()
    expect(button(p, "查看讨论")).to_be_visible()
    sample["expanded"] = card.inner_text().splitlines()
    button(p, "查看讨论").click()
    discussion = p.locator(".discussion")
    expect(discussion).to_contain_text(case.wish)
    relation = discussion.get_by_role("region", name=case.title, exact=True)
    expect(relation.get_by_role("status")).to_have_text(status, timeout=60000)
    expect(button(relation, "核对原工程")).to_be_visible()
    sample["relation"] = relation.inner_text().splitlines()
    assert w.posts == ["launch"]
    print("Idea record", sample["relation"], flush=True)
    return relation


def inspect_and_open(w, stage, case, view, sample):
    p = w.page
    relation = idea(w, case, sample, READY)
    with p.expect_response("**" + SHELF + "/" + view["id"], timeout=150000) as preview:
        button(relation, "核对原工程").click()
    assert preview.value.ok
    current = preview.value.json()
    assert all(current[k] == view[k] for k in ("id", "title", "engineer", "reviewer", "files", "orders"))
    assert current["remaining"] == 0 and current["preview"] != view["preview"]
    sample["remaining"] = current["remaining"]
    dialog = p.get_by_role("dialog", name="核对授权范围")
    expect(button(dialog, "打开原单")).to_be_visible(timeout=60000)
    button(dialog, "查看文件摘要").click()
    for person in ("engineer", "reviewer"):
        expect(dialog).to_contain_text(view[person]["public_key"])
    for name, raw in case.originals.items():
        expect(dialog).to_contain_text(name)
        expect(dialog).to_contain_text(digest(raw))
    sample["review"] = dialog.inner_text().splitlines()
    assert "剩余 0 张" in dialog.inner_text() and w.posts == ["launch"]
    item = follow_item(w.follow[-1], view)
    assert item["phase"] == "returned"
    assert item["link"] not in p.url and stage.name not in p.url
    previous = w.origin
    with p.expect_response(lambda r: r.url.endswith(API + "workspaces") and
                           urlsplit(r.url).netloc != previous and r.ok, timeout=210000) as listing:
        with p.expect_response("**" + API + "workspaces/" + stage.name, timeout=210000) as detail:
            submitted = w.change("打开原单", "reopen")
    assert submitted == dict(id=view["id"], preview=current["preview"], link=item["link"])
    assert listing.value.ok and detail.value.ok
    data = listing.value.json()
    assert data["projectShelf"]["focusGoal"] == detail.value.json()["id"] == stage.name
    assert data["development"]["calls"] == 0 and data["development"]["localText"] is True
    sample["focusGoal"] = data["projectShelf"]["focusGoal"]
    sample["calls"] = data["development"]["calls"]
    task = p.get_by_role("dialog", name="详情", exact=True)
    expect(task).to_contain_text("任务详情", timeout=60000)
    expect(task).to_contain_text(case.wish)
    expect(button(task, "下载完整试用副本")).to_be_visible(timeout=60000)
    expect(button(task, "签收本次交付")).to_be_visible()
    assert w.posts == ["launch"] and item["link"] not in p.url and stage.name not in p.url
    sample["task"] = task.inner_text().splitlines()
    print("Automatic original task", stage.name, flush=True)
    return task


def run_browser(app, home, browser, case, row, cli):
    source = home / "project"
    case.prepare(source)
    with session(app, home, browser, row["first"]) as w:
        view = create(w, case, source, row)
        project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
        row["before"] = cli("orders", "--data", project)
        assert row["before"] == BASE["before"]
        gid = row["goal"] = select_idea(w, case, row)
        assert row["plan"] == BASE["plan"] and row["selected"] == BASE["selected"]
        stage = project / "work/goals" / gid
        w.follow.clear()
        continue_work(w, stage, row)
        progress = row["progress"] = {}
        relation = idea(w, case, progress, ACTIVE)
        origin = w.origin
        start = monotonic()
        expect(relation.get_by_role("status")).to_have_text(READY, timeout=540000)
        progress["refreshMs"] = round(1000 * (monotonic() - start))
        progress["updated"] = relation.inner_text().splitlines()
        items = [follow_item(reply, view) for reply in w.follow]
        assert len({(x["topicId"], x["revision"]) for x in items}) == 1
        progress["phases"] = [x["phase"] for x in items]
        assert items[0]["phase"] in ("queued", "working") and items[-1]["phase"] == "returned"
        assert w.posts == ["launch"] and w.origin == origin
        report = json.loads((stage / "verification-report.json").read_bytes())
        assert report["verdict"] == "PASS" and report["automaticDeliveryCheck"] is True
        assert not (stage / "acceptance.json").exists()
        row["assignment"] = {name: digest((stage / name).read_bytes()) for name in (
            "order-1.json", "trial-1.json", "decision-1.json", "verification-report.json")}
        assert row["order"] == row["assignment"]["order-1.json"]
        button(w.page, "返回工作台").click()
        inspect_and_open(w, stage, case, view, row["first"])
    assert not browser.contexts
    assert not (stage / "acceptance.json").exists()
    row["afterExit"] = cli("orders", "--data", project)
    assert row["afterExit"] == dict(limit=1, goals=[dict(goal=gid, stage="completed")])
    with session(app, home, browser, row["restart"]) as w:
        task = inspect_and_open(w, stage, case, view, row["restart"])
        w.allow.extend(("trial-copy", "archive", "proof"))
        for name, label in (("trial.zip", "下载完整试用副本"), ("changes.zip", "下载修改前后文件"),
                            ("proof.zip", "下载独审核对包")):
            if name == "proof.zip":
                task.get_by_text("查看独审依据", exact=True).first.click()
            with w.page.expect_download(timeout=150000) as download:
                button(task, label).click(timeout=60000)
            download.value.save_as(home / name)
        assert w.posts == ["launch", "trial-copy", "archive", "proof"]
        row["downloads"] = {name: digest((home / name).read_bytes())
                            for name in ("trial.zip", "changes.zip", "proof.zip")}
    row["end"] = cli("orders", "--data", project)
    assert row["end"] == row["afterExit"]
    assert sorted(stage.glob("order-*.json")) == [stage / "order-1.json"]
    for name, sha in row["assignment"].items():
        assert digest((stage / name).read_bytes()) == sha
    reviewer = home / "reviewer-public.json"
    reviewer.write_text(json.dumps(view["reviewer"]))
    result = cli("verify", "--packet", home / "proof.zip", "--reviewer", reviewer)
    assert result["goal"] == gid and result["package"] == row["downloads"]["changes.zip"]
    assert result["trial"] == json.loads((stage / "trial-1.json").read_bytes())
    row["report"] = read_report(home / "proof.zip", gid, case, view, row)
    compare(case, home / "trial.zip", row["report"])
    assert row["report"] == BASE["report"]
    with ZipFile(home / "proof.zip") as z:
        assert "modelReview" not in json.loads(z.read("evidence.json"))
    for root in (source, project / "samples", project.parent / "reference/samples"):
        case.check_tree(root)
    assert not (stage / "acceptance.json").exists()
    row.update(ownerAccepted=False, sourcesIntact=True, trialEqual=True)


def main():
    if sys.flags.optimize:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.out.exists():
        raise FileExistsError(args.out)
    app = args.app.resolve()
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == args.sha256
    with ZipFile(archive) as z:
        for member in z.infolist():
            if not member.is_dir():
                assert (app.parent.parent / member.filename).read_bytes() == z.read(member)
    case = materials()
    assert digest((HERE / "materials.json").read_bytes()) == BASE["materials"]
    assert case.report() == BASE["report"]
    row = dict(package=args.sha256, restart={}, manifest=digest((app.parent / "manifest.json").read_bytes()),
               materials=digest((HERE / "materials.json").read_bytes()), first={})
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = dict(HOME=tmp, TMPDIR=tmp, PATH=os.defpath, LANG="C.UTF-8")

        def cli(*options):
            r = subprocess.run([sys.executable, "-IB", app, *options], cwd=home, env=env,
                               capture_output=True, timeout=180)
            assert r.returncode == 0, (options[0], r.returncode)
            return json.loads(r.stdout)

        row["revision"] = cli("check")["revision"]
        assert row["revision"] == args.revision
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["browser"] = browser.version
        try:
            run_browser(app, home, browser, case, row, cli)
        except Exception as exc:
            row["interrupted"] = type(exc).__name__
            with args.out.with_suffix(".partial.json").open("x", encoding="utf-8") as out:
                json.dump(row, out, ensure_ascii=False, indent=2)
                out.write("\n")
            raise
        finally:
            browser.close()
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(row, out, ensure_ascii=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
