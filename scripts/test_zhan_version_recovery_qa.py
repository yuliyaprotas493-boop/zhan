"""ZM-09. Interrupt one disposable desktop after creation and before destination navigation."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect

import test_zhan_version_baseline_qa as base

CHILD = "隔离测试账户 · 断开后找回续修版"
CREATE = base.SHELF + "/versions/create"
GRANT = "授权并打开续修版"


class DropPage(base.FixturePage):
    block_next = False
    pending = None

    def guard(self, route):
        req = route.request
        url = urlsplit(req.url)
        if (self.block_next and req.is_navigation_request() and req.method == "GET"
                and url.scheme == "http" and url.hostname == "127.0.0.1" and url.port
                and url.netloc != self.origin and url.path == "/stage-e-genui.html"
                and not url.query and not url.fragment):
            # Leave the first GET pending in Chromium. No destination HTML or
            # launch request can be received before the test stops its own app.
            assert self.pending is None
            self.pending = route
            return
        return super().guard(route)


@contextmanager
def interruptible(app, home, browser):
    assert home.name.startswith(base.PREFIX) and home.resolve().parent == Path("/tmp")
    assert not (home/".local/share/zhan").exists()
    env = dict(PATH=os.defpath, HOME=str(home), LANG="C.UTF-8", TMPDIR=str(home), BROWSER="/bin/true %s")
    reader, tty = pty.openpty()
    try:
        proc = subprocess.Popen([app], cwd=home, env=env, stdin=subprocess.DEVNULL,
                                stdout=tty, stderr=subprocess.DEVNULL)
    finally:
        os.close(tty)
    page = None
    try:
        deadline = monotonic()+100
        buf = b""
        while True:
            wait = deadline-monotonic()
            assert wait > 0 and select.select([reader], [], [], wait)[0]
            chunk = os.read(reader, 4096)
            assert chunk
            lines = (buf+chunk).split(b"\n")
            buf = lines.pop()
            found = [l for l in lines if l.startswith(b"http://127.0.0.1:") and b"#launch=" in l]
            if found:
                link, = found
                break
        page = browser.new_page(viewport=dict(width=1280, height=844), service_workers="block")
        yield DropPage(page, link.decode().strip()), proc
    finally:
        os.close(reader)
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=35)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=15)
        if page:
            page.close()


def records(project, goal):
    folder = project/"work/goals"/goal
    return {name: base.digest((folder/name).read_bytes()) for name in (
        "order-1.json", "trial-1.json", "decision-1.json", "verification-report.json", "acceptance.json")}


def cutover(w, proc, parent, first, row, home, case):
    page = w.page
    base.button(page, "从签收版继续修订").click()
    page.get_by_label("续修工程名称").fill(CHILD)
    result = w.send("project-shelf/versions/preview", "核对续修范围")
    assert result.ok
    child = result.json()
    body = result.request.post_data_json
    ref = dict(goal=first["goal"], trial=first["offline"]["trial"], capsuleSha256=first["capsule"])
    assert body == dict(title=CHILD, session=body["session"], **ref)
    assert child["basedOn"] == dict(id=parent["id"], title=base.TITLE,
                                     trialArchiveSha256=first["downloads"]["trial.zip"], **ref)
    assert child["id"] != parent["id"] and child["title"] == CHILD
    assert child["orders"] == child["remaining"] == 1
    assert all(child[role] == parent[role] for role in ("engineer", "reviewer"))
    assert len(child["files"]) == len(case.originals)
    assert {f["path"]: f["sha256"] for f in child["files"]} == case.report()["sources"]
    expect(base.button(page, GRANT)).to_be_visible()
    assert w.posts.count("accept") == 1 and not w.failures
    w.expected = CREATE
    w.block_next = True
    with page.expect_response("**"+CREATE, timeout=180000) as created:
        base.button(page, GRANT).click(no_wait_after=True)
    response = created.value
    assert response.status == 200 and response.request.method == "POST"
    assert response.request.post_data_json == dict(body, preview=child["preview"])
    deadline = monotonic()+45
    while w.pending is None:
        assert monotonic() < deadline
        page.wait_for_timeout(25)
    assert not w.failures and w.expected is None
    assert w.posts == ["launch", "goals", "trial-copy", "archive", "proof", "accept", "preview", "create"]
    project, = (home/".local/share/zhan").glob("zhan-projects-*/"+child["id"]+"/project")
    assert len(list(project.parent.glob("started-*.json"))) == 1
    assert proc.poll() is None
    proc.kill()
    assert proc.wait(timeout=15) == -signal.SIGKILL
    row.update(createStatus=response.status, navigationHeld=True, destinationLaunchCount=0,
               desktopExit=proc.returncode, childId=child["id"], basedOn=child["basedOn"])
    w.pending.abort("aborted")
    print("Registration committed. Destination navigation interrupted before launch.", flush=True)
    return child, project


def scenario(app, home, browser, cli, versions, row):
    first = base.make_case(versions, 0)
    next_case = base.make_case(versions, 1, cumulative=True)
    source = home/"source"
    first.prepare(source)
    root = home/".local/share/zhan"
    with interruptible(app, home, browser) as (w, proc):
        parent = base.launch_project(w, first, source, row)
        data, = root.glob("zhan-projects-*/"+parent["id"]+"/project")
        base.intact(home, data, first)
        (home/"reviewer-public.json").write_text(json.dumps(parent["reviewer"]))
        assert cli("orders", "--data", data) == dict(limit=2, goals=[])
        gid = w.issue(first.wish)
        base.receive(w, data, home, cli, parent, first, gid, row["first"], versions)
        base.fixture_accept_once(w, home, data, row)
        prior = row["parentRecords"] = records(data, gid)
        child, project = cutover(w, proc, parent, row["first"], row, home, next_case)
    assert not browser.contexts

    def verify():
        assert set(root.glob("zhan-projects-*/*/project")) == {data, project}
        assert parent["id"] != child["id"] and not data.samefile(project)
        base.intact(home, data, first)
        assert records(data, gid) == prior
        assert base.ledger(data) == dict(development_orders=1, development_returns=0, development_reuse=0)
        for folder in (project/"samples", project.parent/"reference/samples"):
            next_case.check_tree(folder)
        assert not list((project/"work/goals").glob("g-*"))
        assert base.ledger(project) == dict(development_orders=0, development_returns=0, development_reuse=0)
        assert not list(project.rglob("acceptance.json"))
        return dict(parent=base.ledger(data), child=base.ledger(project), originalAndReferenceIntact=True)

    row["beforeRestart"] = verify()
    with base.session(app, home, browser, 1280, row["application"], home, watcher=base.FixturePage) as w:
        p = w.page
        with p.expect_response("**"+base.SHELF, timeout=120000) as projects:
            base.button(p, "工程项目").click()
        listing = projects.value.json()
        assert not listing["blocked"] and len(listing["items"]) == 2
        assert {it["id"] for it in listing["items"]} == {parent["id"], child["id"]}
        row["titles"] = sorted(it["title"] for it in listing["items"])
        for plan in (parent, child):
            with p.expect_response("**"+base.SHELF+"/"+plan["id"], timeout=120000) as detail:
                base.button(p, plan["title"]).click()
            assert detail.value.ok
            view = detail.value.json()
            assert all(view[k] == plan[k] for k in ("id", "title", "engineer", "reviewer", "orders", "files"))
            assert view["remaining"] == 1 and view.get("basedOn") == plan.get("basedOn")
            dialog = p.get_by_role("dialog", name="核对授权范围")
            expect(dialog).to_contain_text("剩余 1 张")
            if plan is parent:
                base.button(dialog, "取消").click()
        assert w.posts == ["launch"]
        assert w.change("确认打开工程", "reopen") == dict(id=child["id"], preview=view["preview"])
        expect(p.locator("body")).to_contain_text("续修自", timeout=60000)
        for text in (CHILD, base.TITLE, gid):
            expect(p.locator("body")).to_contain_text(text)
        assert w.posts == ["launch"] and not w.failures
    row["afterRestart"] = verify()
    assert row["afterRestart"] == row["beforeRestart"]
    row["parentEnd"] = cli("orders", "--data", data)
    row["childEnd"] = cli("orders", "--data", project)
    assert row["parentEnd"] == dict(limit=2, goals=[dict(goal=gid, stage="已签收")])
    assert row["childEnd"] == dict(limit=1, goals=[])
    row.update(parentRemaining=1, childRemaining=1, fixtureReceipts=1, secondAccepted=False)
    print("Cold reopen verified, single child, no work or repeat acceptance.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    base.run(args.app.resolve(), args.out, "e3d4bec0797afe1fea2bcfe66713ed2d613d039d",
             "29d470980c34004d9f1789ab6727e82a78b236063991230b3db6287eaa955462", scenario)
