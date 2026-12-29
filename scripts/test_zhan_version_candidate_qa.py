"""ZM-09 installed follow-up, confined to the baseline's disposable test account."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from playwright.sync_api import expect

from test_zhan_version_baseline_qa import (
    HERE, SHELF, TITLE, FixturePage, button, digest, fixture_accept_once, intact, launch_project,
    ledger, make_case, receive, run, session,
)

CHILD = "隔离测试账户 · 链接期限续修"
BEGIN = "从签收版继续修订"
GRANT = "授权并打开续修版"
BASELINE = json.loads((HERE / "baseline-3ff73619.json").read_bytes())
VERSIONS = "project-shelf/versions/"


def project_path(home, view):
    project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
    assert project.resolve().is_relative_to(home / ".local/share/zhan")
    return project


def proof_snapshot(project, gid):
    folder = project / "work/goals" / gid
    return {name: digest((folder / name).read_bytes()) for name in (
        "order-1.json", "trial-1.json", "decision-1.json", "verification-report.json", "acceptance.json")}


def check_sources(project, expected):
    expected.check_tree(project / "samples")
    expected.check_tree(project.parent / "reference/samples")


def check_review(dialog, child, remaining):
    source = child["basedOn"]
    for value in (CHILD, TITLE, source["goal"], source["trialArchiveSha256"],
                  f"工单上限 1 张，剩余 {remaining} 张", child["engineer"]["public_key"],
                  child["reviewer"]["public_key"]):
        expect(dialog).to_contain_text(value, timeout=30000)
    for item in child["files"]:
        entry = dialog.get_by_role("listitem").filter(has_text=item["sha256"])
        expect(entry).to_contain_text(item["path"])
    return dialog.inner_text().splitlines()


def check_workspace(page, gid):
    visible = page.locator("body")
    expect(visible).to_contain_text("续修自", timeout=45000)
    for text in (CHILD, TITLE, gid):
        expect(visible).to_contain_text(text)
    return visible.inner_text().splitlines()


def open_version(w, parent_view, case, row):
    p = w.page
    first = row["first"]
    expect(button(p, BEGIN)).to_be_visible(timeout=60000)
    button(p, BEGIN).click()
    dialog = p.get_by_role("dialog", name=BEGIN, exact=True)
    dialog.get_by_label("续修工程名称").fill(CHILD)
    row["versionForm"] = dialog.inner_text().splitlines()
    assert not dialog.locator("input[type=file]").count()
    response = w.send(VERSIONS + "preview", "核对续修范围")
    assert response.ok, response.status
    body = response.request.post_data_json
    ref = dict(goal=first["goal"], trial=first["offline"]["trial"], capsuleSha256=first["capsule"])
    assert set(body) == {"session", "goal", "trial", "capsuleSha256", "title"}
    assert body == dict(session=body["session"], title=CHILD, **ref)
    child = response.json()
    expected = dict(**ref, title=TITLE, id=parent_view["id"],
                    trialArchiveSha256=first["downloads"]["trial.zip"])
    assert child["basedOn"] == expected
    assert child["id"] != parent_view["id"] and child["title"] == CHILD
    assert child["remaining"] == child["orders"] == 1
    for key in ("engineer", "reviewer"):
        assert child[key] == parent_view[key]
    assert len(child["files"]) == len(case.originals)
    assert {item["path"]: (item["size"], item["sha256"]) for item in child["files"]} == {
        name: (len(raw), digest(raw)) for name, raw in case.originals.items()}
    row["basedOn"] = child["basedOn"]
    row["childId"] = child["id"]
    row["previewFields"] = sorted(body)
    review = p.get_by_role("dialog", name="核对续修范围", exact=True)
    expect(button(review, GRANT)).to_be_visible()
    row["versionReview"] = check_review(review, child, 1)
    assert w.posts == ["launch", "goals", "trial-copy", "archive", "proof", "accept", "preview"]
    assert w.expected is None
    w.expected = SHELF + "/versions/create"
    posted = w.change(GRANT, "versions/create")
    assert posted == dict(body, preview=child["preview"]) and w.expected is None
    row["createFields"] = sorted(posted)
    row["versionHome"] = check_workspace(p, first["goal"])
    assert w.posts == ["launch"] and first["goal"] in p.locator("body").inner_text()
    print("Version opened with the original trial and two original public identities", flush=True)
    return child


def check_patches(w, home, kit, second, row):
    """Use actual downloads on a copy of version 1, independent of the workspaces."""
    p = w.page
    p.get_by_text("使用 Git 补丁", exact=True).first.click()
    scratch = kit / "patch-check"
    shutil.copytree(kit / "source", scratch)
    second.check_tree(scratch)
    row["patches"] = {}
    for name, label, forward in (("forward.patch", "下载修改补丁", True),
                                 ("reverse.patch", "下载回退补丁", False)):
        with p.expect_download(timeout=90000) as dl:
            button(p, label).click(timeout=45000)
        patch = kit / name
        dl.value.save_as(patch)
        result = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=scratch,
                                env=dict(PATH=os.defpath, HOME=str(home), LANG="C.UTF-8"),
                                capture_output=True, timeout=30)
        assert result.returncode == 0, (label, result.returncode)
        second.check_tree(scratch, trial=forward)
        row["patches"][name] = digest(patch.read_bytes())
    row["rollbackEqualFirst"] = True


def inspect(p, original, remaining):
    with p.expect_response("**" + SHELF + "/" + original["id"], timeout=160000) as preview:
        button(p, original["title"]).click()
    assert preview.value.ok, preview.value.status
    view = preview.value.json()
    for key in ("title", "id", "engineer", "reviewer", "orders", "files"):
        assert view[key] == original[key]
    assert view["remaining"] == remaining and view.get("basedOn") == original.get("basedOn")
    expect(button(p, "确认打开工程")).to_be_visible(timeout=60000)
    return view


def cold_reopen(w, parent_view, child_view, row):
    p = w.page
    with p.expect_response("**" + SHELF, timeout=120000) as projects:
        button(p, "工程项目").click()
    listed = projects.value.json()
    assert listed["blocked"] == 0 and len(listed["items"]) == 2
    assert {item["id"] for item in listed["items"]} == {parent_view["id"], child_view["id"]}
    expect(button(p, CHILD)).to_be_visible()
    row["projects"] = p.get_by_role("dialog", name="工程项目").inner_text().splitlines()
    dialog = p.get_by_role("dialog", name="核对授权范围")
    parent = inspect(p, parent_view, 1)
    expect(dialog).to_contain_text("工单上限 2 张，剩余 1 张")
    row["parentReview"] = dialog.inner_text().splitlines()
    button(dialog, "取消").click()
    child = inspect(p, child_view, 0)
    row["childReview"] = check_review(dialog, child, 0)
    row["remaining"] = dict(parent=parent["remaining"], child=child["remaining"])
    assert w.posts == ["launch"]
    assert w.change("确认打开工程", "reopen") == dict(id=child["id"], preview=child["preview"])
    row["reopened"] = check_workspace(p, row["first"]["goal"])
    w.detail(row["second"]["goal"])
    expect(button(p, "签收本次交付")).to_be_visible(timeout=60000)
    expect(button(p, BEGIN)).to_have_count(0)
    assert w.posts == ["launch"] and not w.failures
    print("After restart: both projects, original order and separate limits", flush=True)


def scenario(app, home, browser, cli, versions, row):
    row.update(liveDispatch=False, restart={})
    assert not (home / ".local/share/zhan").exists()
    first = make_case(versions, 0)
    second = make_case(versions, 1, cumulative=True)
    assert first.report() == BASELINE["first"]["report"]
    source = home / "source"
    first.prepare(source)
    with session(app, home, browser, 1280, row["application"], home, watcher=FixturePage) as w:
        parent_view = launch_project(w, first, source, row)
        parent = project_path(home, parent_view)
        intact(home, parent, first)
        reviewer = home / "reviewer-public.json"
        reviewer.write_text(json.dumps(parent_view["reviewer"]))
        row["before"] = cli("orders", "--data", parent)
        assert row["before"] == dict(limit=2, goals=[])
        gid = w.issue(first.wish)
        receive(w, parent, home, cli, parent_view, first, gid, row["first"], versions)
        expect(button(w.page, BEGIN)).to_have_count(0)
        fixture_accept_once(w, home, parent, row)
        row["parentRecords"] = proof_snapshot(parent, gid)
        child_view = open_version(w, parent_view, second, row)
        child = project_path(home, child_view)
        assert parent != child and not parent.samefile(child)
        intact(home, parent, first)
        check_sources(child, second)
        row["parentAfterCreation"] = cli("orders", "--data", parent)
        row["childAfterCreation"] = cli("orders", "--data", child)
        assert row["parentAfterCreation"] == dict(limit=2, goals=[dict(goal=gid, stage="已签收")])
        assert row["childAfterCreation"] == dict(limit=1, goals=[])
        assert ledger(child) == dict(development_orders=0, development_reuse=0, development_returns=0)
        next_id = w.issue(second.wish)
        assert next_id != gid
        # The UI already created the child without uploading files. Only the independent offline
        # check that follows uses this copy of the first trial, after the second order was issued.
        kit = home / "child-offline"
        kit.mkdir()
        shutil.copytree(home / gid / "restored", kit / "source")
        second.check_tree(kit / "source")
        shutil.copyfile(reviewer, kit / "reviewer-public.json")
        receive(w, child, kit, cli, child_view, second, next_id, row["second"], versions)
        assert row["second"]["report"]["sources"] == row["first"]["report"]["results"]
        assert row["second"]["matchesVersion"] == dict(first=False, independent=False,
                                                      cumulative=True, original=False)
        expect(button(w.page, BEGIN)).to_have_count(0)
        check_patches(w, home, kit, second, row)
        assert w.posts == ["launch", "goals", "trial-copy", "archive", "proof"]
        row["childOperations"] = list(w.posts)
    assert not browser.contexts
    with session(app, home, browser, 1280, row["restart"], home, watcher=FixturePage) as w:
        cold_reopen(w, parent_view, child_view, row)
    row["parentEnd"] = cli("orders", "--data", parent)
    row["childEnd"] = cli("orders", "--data", child)
    assert row["parentEnd"] == row["parentAfterCreation"]
    assert row["childEnd"] == dict(limit=1, goals=[dict(goal=next_id, stage="completed")])
    assert proof_snapshot(parent, gid) == row["parentRecords"]
    for project in (parent, child):
        assert ledger(project) == dict(development_orders=1, development_reuse=0, development_returns=0)
    assert not list((child / "work/goals").glob("g-*/acceptance.json"))
    intact(home, parent, first)
    check_sources(child, second)
    row.update(originalsIntact=True, fixtureReceipts=1, secondAccepted=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.app.resolve(), args.out, args.revision, args.sha256, scenario)
