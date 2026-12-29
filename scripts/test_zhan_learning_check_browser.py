"""Installed V9 only. Two verified local-text orders in a fresh disposable test account."""
import argparse
from functools import partial
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect
from test_zhan_reuse_browser import ALLOW, DISABLED, ENABLED, STOP, change
from test_zhan_text_lifecycle import API
from test_zhan_version_baseline_qa import (
    CONFIRM, PREFIX, TITLE, Case, FixturePage, button, compare, digest, final, intact,
    launch_project, ledger, read_report, run, session, take,
)
from test_zhan_version_candidate_qa import project_path, proof_snapshot

# Frozen inputs and independent byte expectations for test_learning_check.Installed.
# Each order starts from the original project, including its unchanged third file.
ORIGINAL = {"a.txt": b"red blue\n", "b.txt": b"red\n", "c.txt": b"blue\n"}
FIRST = Case(TITLE, "把“red”改为“green”", ORIGINAL,
             {"a.txt": b"green blue\n", "b.txt": b"green\n", "c.txt": b"blue\n"},
             {"a.txt": 1, "b.txt": 1})
SECOND = Case(TITLE, "把“blue”改为“green”", ORIGINAL,
              {"a.txt": b"red green\n", "b.txt": b"red\n", "c.txt": b"green\n"},
              {"a.txt": 1, "c.txt": 1})
SUMMARY = "这次改动和以往有多少重合？"
CHECK = "与历史联改记录核对"


class LearningPage(FixturePage):
    """Also pin the submitted body before forwarding any owner decision or check."""
    payload = None

    def guard(self, route):
        request = route.request
        path = urlsplit(request.url).path
        if request.method == "POST" and path.endswith(("/accept", "/learning", "/learning-check")):
            if path != self.expected or not self.payload or request.post_data_json != self.payload:
                self.failures.append("unexpected owner request")
                return route.abort()
            self.payload = None
        return super().guard(route)


def section(p):
    return p.get_by_role("region", name="签收后的经验")


def decision(w, order, label, action, status, rev=None):
    assert not w.failures and w.expected is w.payload is None
    gid, capsule = order["goal"], order["capsule"]
    w.expected = API + f"workspaces/{gid}/" + ("accept" if action == "accept" else "learning")
    w.payload = dict(capsuleSha256=capsule)
    if rev:
        w.payload.update(action=action, revision=rev)
    revision = change(w.page, gid, capsule, label, action, status, rev)
    assert w.expected is w.payload is None
    return revision


def receive(w, project, home, cli, view, case, order):
    gid = order["goal"] = w.issue(case.wish)
    order["capsule"] = final(project, gid)
    w.detail(gid)
    p = w.page
    dialog = p.get_by_role("dialog")
    expect(dialog).to_contain_text(case.wish, timeout=60000)
    expect(button(dialog, "签收本次交付")).to_be_visible(timeout=60000)
    expect(dialog).to_contain_text("没有模型调用或外部费用")
    expect(dialog.get_by_text(SUMMARY, exact=True)).to_have_count(0)
    kit = home / gid
    kit.mkdir()
    take(w, gid, "trial-copy", "下载完整试用副本", kit / "trial.zip")
    take(w, gid, "archive", "下载修改前后文件", kit / "changes.zip")
    dialog.get_by_text("查看独审依据", exact=True).first.click()
    take(w, gid, "proof", "下载独审核对包", kit / "proof.zip")
    order["downloads"] = {name: digest((kit / name).read_bytes())
                          for name in ("trial.zip", "changes.zip", "proof.zip")}
    args = ("--packet", kit / "proof.zip", "--reviewer", home / "reviewer-public.json")
    checked = cli("verify", *args)
    assert checked["goal"] == gid and checked["package"] == order["downloads"]["changes.zip"]
    assert checked["trial"] == json.loads((project / "work/goals" / gid / "trial-1.json").read_bytes())
    order["report"] = read_report(kit / "proof.zip", gid, case, view, order)
    compare(case, kit / "trial.zip", order["report"])
    with ZipFile(kit / "proof.zip") as proof:
        assert "modelReview" not in json.loads(proof.read("evidence.json"))
        trial = json.loads(proof.read("trial.json"))
        if case is SECOND:
            assert "获准的 1 组" in trial["understanding"] and "1 份没有匹配" in trial["understanding"]
            assert FIRST.wish not in json.dumps(trial, ensure_ascii=False)
    restored = kit / "restored"
    order["offline"] = cli("trial", *args, "--source", home / "source", "--destination", restored)
    assert order["offline"] == dict(goal=gid, trial=checked["trial"], sourceCount=3, changedCount=2,
                                    trialArchiveSha256=order["downloads"]["trial.zip"])
    case.check_tree(restored, trial=True)
    print(gid, "已核对原件、试用副本、变更、独审签名与离线还原", flush=True)


def accept_fixture(w, home, project, case, row):
    assert row["fixture"] == TITLE and row["realUserAccepted"] is False
    assert row["liveDispatch"] is False and case in (FIRST, SECOND)
    intact(home, project, case)
    order = row["first" if case is FIRST else "second"]
    gid = order["goal"]
    previous = [] if case is FIRST else [row["first"]["goal"]]
    goals = project / "work/goals"
    assert sorted(f.name for f in goals.glob("g-*")) == sorted([*previous, gid])
    assert [f.parent.name for f in goals.glob("g-*/acceptance.json")] == previous
    assert ledger(project) == dict(development_orders=1 + len(previous),
                                   development_reuse=len(previous), development_returns=0)
    assert order["report"] == case.report() and order["receiptCount"] > 0
    assert order["offline"]["goal"] == gid and w.posts.count("accept") == len(previous)
    confirmations = []

    def confirm(dialog):
        if not confirmations and dialog.type == "confirm" and dialog.message == CONFIRM:
            confirmations.append(gid)
            return dialog.accept()
        w.failures.append("unexpected confirmation")
        dialog.dismiss()

    p = w.page
    p.on("dialog", confirm)
    try:
        rev = decision(w, order, "签收本次交付", "accept", "available")
    finally:
        p.remove_listener("dialog", confirm)
    assert confirmations == [gid] and not w.failures
    expect(section(p)).to_contain_text("还没有允许复用。", timeout=60000)
    order["proof"] = proof_snapshot(project, gid)
    print(gid, "仅隔离测试账户签收", flush=True)
    return rev


def check(w, order, root, *, stopped=False):
    p = w.page
    details = section(p).locator("details").filter(has_text=SUMMARY)
    details.get_by_text(SUMMARY, exact=True).click()
    expect(details).to_contain_text("无法证明施工者用了提示或提高了效率")
    assert w.expected is w.payload is None
    w.payload = dict(capsuleSha256=order["capsule"])
    response = w.send(f"workspaces/{order['goal']}/learning-check", CHECK)
    assert response.status == 200 and w.payload is None, response.status
    expected = dict(version=1, goalId=order["goal"], capsuleSha256=order["capsule"], changed=2)
    if stopped:
        expected.update(status="unavailable", groups=0, inside=0, unchanged=0, outside=0)
        message = "本次实改 2 份。没有仍获准、又和本次改动有交集的历史联改记录，无法比较。"
    else:
        expected.update(status="compared", groups=1, inside=1, unchanged=1, outside=1)
        message = "本次实改 2 份，其中 1 份在 1 组获准的历史联改记录里，1 份在这些组以外。组内还有 1 份本次未改。重复文件只算一次。"
    result = response.json()
    assert json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True)
    status = details.get_by_role("status")
    expect(status).to_have_text(message, timeout=60000)
    tag = "withdrawn" if stopped else "compared"
    for width in (1280, 390):
        p.set_viewport_size(dict(width=width, height=844))
        details.scroll_into_view_if_needed()
        expect(status).to_be_in_viewport(ratio=1)
        assert details.evaluate("d => d.scrollWidth <= d.clientWidth && document.documentElement.scrollWidth <= innerWidth")
        p.screenshot(path=root / f"{tag}-{width}.png", animations="disabled")
    p.set_viewport_size(dict(width=1280, height=844))
    print(message, flush=True)
    return dict(response=result, displayed=message)


def scenario(root, app, home, browser, cli, versions, row):
    assert home.resolve().parent == Path("/tmp") and home.name.startswith(PREFIX)
    assert not home.is_symlink() and not (home / ".local/share/zhan").exists()
    row.update(liveDispatch=False, signatureByTestOwner=True, baselineMaterials=row.pop("materials"),
               materials=FIRST.report()["sources"], case="learning-check")
    source = home / "source"
    FIRST.prepare(source)
    first, second = row["first"], row["second"]
    with session(app, home, browser, 1280, row["application"], root, watcher=LearningPage) as w:
        view = launch_project(w, FIRST, source, row)
        project = project_path(home, view)
        intact(home, project, FIRST)
        (home / "reviewer-public.json").write_text(json.dumps(view["reviewer"]))
        assert cli("orders", "--data", project) == dict(limit=2, goals=[])
        receive(w, project, home, cli, view, FIRST, first)
        revision = accept_fixture(w, home, project, FIRST, row)
        requests = project / "work/private/reuse-requests"
        assert not list(requests.glob("*.json"))
        waiting = decision(w, first, ALLOW, "allow", "waiting", revision)
        expect(section(w.page)).to_contain_text(ENABLED, timeout=240000)
        signed, = requests.glob("*.sig")
        assert signed.stat().st_size > 0
        row["reuseReviewed"] = True
        w.reopen()
        receive(w, project, home, cli, view, SECOND, second)
        accept_fixture(w, home, project, SECOND, row)
        row["enabled"] = check(w, second, root)
        w.detail(first["goal"])
        expect(section(w.page)).to_contain_text(ENABLED, timeout=60000)
        decision(w, first, STOP, "stop", "disabled", waiting)
        expect(section(w.page)).to_contain_text(DISABLED, timeout=60000)
        w.detail(second["goal"])
        row["stopped"] = check(w, second, root, stopped=True)
        delivery = ["goals", "trial-copy", "archive", "proof", "accept"]
        assert w.posts == ["launch", *delivery, "learning", *delivery, "learning-check", "learning", "learning-check"]
        row["operations"] = list(w.posts)
    row["end"] = cli("orders", "--data", project)
    assert {g["goal"]: g["stage"] for g in row["end"]["goals"]} == {
        first["goal"]: "已签收", second["goal"]: "已签收"}
    assert ledger(project) == dict(development_orders=2, development_reuse=2, development_returns=0)
    for order in (first, second):
        assert order["proof"] == proof_snapshot(project, order["goal"])
    intact(home, project, FIRST)
    row.update(originalsIntact=True, proofsIntact=True, fixtureReceipts=2, passed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.app.resolve(), args.out, args.revision, args.sha256, partial(scenario, args.out.parent))
