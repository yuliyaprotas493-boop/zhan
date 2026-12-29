"""Installed ZM-10 UI recheck using the frozen original documents. Never accept a delivery."""
import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect
from test_zhan_idea_commission_baseline_qa import (
    API, HERE, SHELF, SPEC, Steps, button, digest, downloads, register, run, session, verify, wait_for_delivery,
)
from test_zhan_idea_followup_candidate import (
    PersonalPage, inspect_and_open, session as restart_session,
)

OLD = json.loads((HERE / "baseline-e3d4bec0.json").read_bytes())
COMMISSIONS = SHELF + "/commissions/"
START = "交给工程"
OPEN = "打开并交办"


class Watch(PersonalPage):
    armed = None

    def guard(self, route):
        req = route.request
        url = urlsplit(req.url)
        if (self.armed and req.method == "POST" and url.scheme == "http" and url.netloc == self.origin
                and not url.query and not url.fragment and url.path == self.armed):
            self.armed = None
            self.posts.append(url.path.rsplit("/", 1)[-1])
            return route.continue_()
        return super().guard(route)

    @contextmanager
    def next_action(self, path):
        assert self.armed is None and path in {COMMISSIONS + s for s in ("projects", "preview", "open")}
        self.armed = path
        try:
            yield
            assert self.armed is None
        finally:
            self.armed = None


def record_note(steps, case, view, project, cli):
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
    expect(button(discussion, START)).to_be_visible(timeout=60000)
    row["justSaved"] = discussion.inner_text().splitlines()
    row["justSavedButtons"] = discussion.get_by_role("button").all_inner_texts()
    steps.click("revisit", "返回工作台")
    card = p.locator(".mv9-task-section .wish-row").filter(has_text=case.wish)
    expect(card).to_have_count(1, timeout=60000)
    row["personal"] = p.locator("body").inner_text().splitlines()
    if card.get_attribute("aria-expanded") == "false":
        steps.click("revisit", case.wish, card)
    steps.click("revisit", "查看讨论")
    expect(discussion).to_contain_text(case.wish, timeout=60000)
    expect(button(discussion, START)).to_be_visible(timeout=60000)
    row["beforeDispatch"] = cli("orders", "--data", project)
    assert row["beforeDispatch"] == row["beforeIdea"]
    row["discussion"] = discussion.inner_text().splitlines()
    row["buttons"] = discussion.get_by_role("button").all_inner_texts()
    for key in ("justSaved", "discussion"):
        assert case.wish in row[key]
        for phrase in ("最近哪一次真实经历", "先找一个反复出现的具体难处", "围绕「把「想了解组织成员"):
            assert phrase in "\n".join(OLD[key]) and phrase not in "\n".join(row[key])
    assert w.posts == ["launch", "deliberations"] and view["remaining"] == 1
    print("Saved and revisited the original instruction without dispatch", flush=True)


def invoke(steps, group, label, target, op):
    path = COMMISSIONS + op
    with steps.w.next_action(path):
        with steps.p.expect_response("**" + path, timeout=165000) as reply:
            steps.click(group, label, target)
    return reply.value


def choose(steps, group, view):
    p, row = steps.p, steps.row
    reply = invoke(steps, group, START, button(p.locator(".discussion"), START), "projects")
    assert reply.ok, reply.status
    req = reply.request.post_data_json
    assert set(req) == {"session", "topicId", "revision"}
    data = reply.json()
    assert set(data) == {"items", "blocked"} and not data["blocked"]
    entry, = data["items"]
    assert set(entry) == {"id", "title", "sources", "orders", "remaining", "assigned"}
    assert entry["id"] == view["id"] and entry["title"] == view["title"]
    assert entry["orders"] == entry["remaining"] == 1 and entry["sources"] == 2
    assert not entry["assigned"]
    projects = p.get_by_role("dialog", name="选择本机文字工程", exact=True)
    choice = button(projects, entry["title"])
    expect(choice).to_be_visible(timeout=60000)
    sample = row[group] = dict(projectList=p.locator("body").inner_text().splitlines(),
                               projectRequestFields=sorted(req))
    reply = invoke(steps, group, entry["title"], choice, "preview")
    assert reply.request.post_data_json == dict(req, id=view["id"])
    sample["previewFields"] = sorted(reply.request.post_data_json)
    return reply


def review(steps, group, view, project, case):
    p = steps.p
    reply = choose(steps, group, view)
    assert reply.ok, reply.status
    body = reply.json()
    req = reply.request.post_data_json
    assert body["topicId"] == req["topicId"] and body["revision"] == req["revision"]
    assert body["text"] == case.wish
    assert body["textPlan"] == OLD["plan"] == dict(
        before=SPEC["before"], after=SPEC["after"], matches=case.matches)
    current = body["project"]
    for k in ("id", "title", "files", "engineer", "reviewer", "orders", "remaining"):
        assert current[k] == view[k]
    expect(button(p, OPEN)).to_be_visible(timeout=60000)
    review = p.get_by_role("dialog", name="核对交办范围", exact=True)
    sample = steps.row[group]
    sample["plan"] = body["textPlan"]
    sample["remaining"] = current["remaining"]
    sample["screen"] = review.inner_text().splitlines()
    sample["controls"] = review.get_by_role("button").all_inner_texts()
    visible = "\n".join(sample["screen"])
    assert case.wish in visible and case.title in visible
    assert re.search(r"拟修改\s*1\s*份副本，共\s*1\s*处", visible)
    assert all(name in sample["screen"] for name in case.originals)
    assert all(view[role][key] in visible for role in ("engineer", "reviewer") for key in ("member", "public_key"))
    if group == "cancel":
        steps.click("inspect", "查看文件摘要", button(review, "查看文件摘要"))
        for source in case.report()["sources"].values():
            expect(review).to_contain_text(source)
        sample["withHashes"] = review.inner_text().splitlines()
    assert re.search(r"占用\s*1\s*张", visible) and re.search(r"剩余\s*0\s*张", visible)
    assert "施工程序" in visible and "独立复核程序" in visible
    assert re.search("停|撤回", visible)
    assert not list((project / "work/goals").glob("g-*"))
    assert not steps.w.failures
    return req, current


def cancel(steps, case, project, cli, group):
    p = steps.p
    label = "返回" if group == "noMatch" else "取消"
    steps.click(group, label, button(p.get_by_role("dialog").last, label))
    expect(button(p.locator(".discussion"), START)).to_be_visible(timeout=60000)
    expect(p.locator(".discussion")).to_contain_text(case.wish)
    sample = steps.row[group]
    sample["backToIdea"] = p.locator(".discussion").inner_text().splitlines()
    sample["ordersAfter"] = cli("orders", "--data", project)
    assert sample["ordersAfter"] == steps.row["beforeIdea"]
    assert "open" not in steps.w.posts and not steps.w.failures
    print("Cancelled with original note and unused quota", flush=True)


def submit(steps, project, view, case):
    w, p, row = steps.w, steps.p, steps.row
    req, current = review(steps, "dispatch", view, project, case)
    previous = w.origin
    assert w.posts.count("projects") == w.posts.count("preview") == 2
    assert "open" not in w.posts
    with w.next_action(COMMISSIONS + "open"):
        with p.expect_response(lambda r: r.url.endswith(API + "workspaces") and
                               urlsplit(r.url).netloc != previous and r.ok, timeout=220000) as listing:
            with p.expect_response(lambda r: re.fullmatch(API + r"workspaces/g-[0-9a-f]{10}",
                                   urlsplit(r.url).path) and r.ok, timeout=220000) as task:
                posted = steps.change("dispatch", OPEN, "commissions/open")
    assert posted == dict(req, preview=current["preview"])
    row["dispatch"]["openFields"] = sorted(posted)
    data = listing.value.json()
    gid = task.value.json()["id"]
    assert re.fullmatch("g-[a-f0-9]{10}", gid)
    assert data["projectShelf"]["focusGoal"] == gid and w.posts == ["launch"]
    assert data["development"]["calls"] == 0 and data["development"]["localText"] is True
    row["goal"] = row["focusGoal"] = gid
    row["reselected"] = False
    assert not any(path.startswith(API + "personal-intake") for path in w.reads)
    assert sum(path == COMMISSIONS + "open" for path, _ in steps.posts) == 1
    print("Opened and dispatched", gid, flush=True)
    return project / "work/goals" / gid


def keep_screen(steps):
    p = steps.p
    if not p.is_closed() and "#" not in p.url:
        steps.row["diagnosticScreen"] = p.locator("body").inner_text().splitlines()
    steps.totals()


def scenario(app, home, browser, cli, case, row):
    assert row["materials"] == OLD["materials"] and case.report() == OLD["report"]
    with session(app, home, browser, 1280, row["application"], home, watcher=Watch) as w:
        steps = Steps(w, row)
        try:
            view, project = register(steps, home, case, cli)
            record_note(steps, case, view, project, cli)
            original = w.origin
            review(steps, "cancel", view, project, case)
            cancel(steps, case, project, cli, "cancel")
            assert w.origin == original
            for root in (home / "source", project / "samples", project.parent / "reference/samples"):
                case.check_tree(root)
            row["cancel"]["sourcesIntact"] = True
            stage = submit(steps, project, view, case)
            wait_for_delivery(steps, case, stage)
            assert not steps.log.get("result")
            downloads(steps, home)
            assert w.posts == ["launch", "trial-copy", "archive", "proof"] and w.armed is None
            steps.totals()
            row["comparison"] = {
                "old": dict(OLD["counts"]["dispatch"], reselected=OLD["reselected"]),
                "current": dict(row["counts"]["dispatch"], reselected=row["reselected"]),
            }
            assert row["comparison"]["current"] == dict(clicks=3, confirmations=1, reselected=False)
        except Exception:
            keep_screen(steps)
            raise
    assert not browser.contexts
    assert not (stage / "acceptance.json").exists()
    row["order"] = digest((stage / "order-1.json").read_bytes())
    row["restart"] = {}
    with restart_session(app, home, browser, row["restart"]) as reopened:
        inspect_and_open(reopened, stage, case, view, row["restart"])
    assert row["restart"]["focusGoal"] == row["goal"]
    assert row["restart"]["remaining"] == 0 and row["restart"]["calls"] == 0
    assert row["order"] == digest((stage / "order-1.json").read_bytes())
    verify(steps, home, cli, project, view, case)
    assert row["report"] == OLD["report"]
    row["trialArchiveMatchesBaseline"] = row["downloads"]["trial.zip"] == OLD["downloads"]["trial.zip"]


def no_match(app, home, browser, cli, case, row):
    """A fresh, separate application home. The invalid instruction never opens the project."""
    missing = "首次使用名册索引"
    assert all(missing.encode() not in raw for raw in case.originals.values())
    other = replace(case, wish="把「首次使用名册索引」改成「成员名册」。", matches={}, expected=case.originals)
    with session(app, home, browser, 1280, row["application"], home, watcher=Watch) as w:
        steps = Steps(w, row)
        try:
            view, project = register(steps, home, case, cli)
            record_note(steps, other, view, project, cli)
            origin = w.origin
            response = choose(steps, "noMatch", view)
            assert not response.ok
            row["noMatch"]["status"] = response.status
            panel = w.page.get_by_role("dialog").last
            expect(button(panel, "返回")).to_be_visible(timeout=45000)
            row["noMatch"]["error"] = panel.inner_text().splitlines()
            expect(button(w.page, OPEN)).to_have_count(0)
            cancel(steps, other, project, cli, "noMatch")
            assert w.origin == origin and not w.failures
            assert not any(path == COMMISSIONS + "open" for path, _ in steps.posts)
            assert re.search("未找到|没有找到|未命中|没有命中|未匹配|没有匹配|找不到|未占用|修改原话|改写原话",
                             "\n".join(row["noMatch"]["error"]))
            steps.totals()
        except Exception:
            keep_screen(steps)
            raise
    row["end"] = cli("orders", "--data", project)
    assert row["end"] == dict(limit=1, goals=[])
    for root in (home / "source", project / "samples", project.parent / "reference/samples"):
        case.check_tree(root)
    row.update(ownerAccepted=False, sourcesIntact=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("out", type=Path)
    parser.add_argument("--no-match", action="store_true")
    args = parser.parse_args()
    run(args.app.resolve(), args.out, args.revision, args.sha256, no_match if args.no_match else scenario)
