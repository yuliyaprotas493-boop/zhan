"""ZM-09 single-use isolated account. Real installed pages and same-origin business requests."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import test_zhan_version_baseline_qa as baseline
from test_zhan_project_switch import API, SHELF

NAME = "隔离测试账户 · 核对续修权限"
PREVIEW = SHELF + "/versions/preview"
CREATE = SHELF + "/versions/create"
RETURN = SHELF + "/return"
REOPEN = SHELF + "/reopen"


class LocalChecks(baseline.FixturePage):
    """Permit only the explicitly scheduled local operations on the temporary desktop."""
    scheduled = None

    def guard(self, route):
        request = route.request
        target = urlsplit(request.url)
        if (self.scheduled and request.method == "POST" and target.scheme == "http"
                and target.netloc == self.origin and not target.query and not target.fragment
                and target.path == self.scheduled[0]):
            self.scheduled.pop()
            return route.continue_()
        return super().guard(route)

    def read(self, path):
        assert path in (API+"workspaces", SHELF) or re.fullmatch(SHELF+"/[a-f0-9]{64}", path)
        reply = self.page.evaluate("""async path => {
          const r = await fetch(path, {mode: 'same-origin', cache:'no-store'});
          return [r.status, await r.json()]
        }""", path)
        assert reply[0] == 200, reply[0]
        return reply[1]

    def send_local(self, path, body, *, copies=1):
        assert path in (PREVIEW, CREATE, RETURN, REOPEN)
        assert not self.scheduled and copies in (1, 2)
        self.scheduled = [path] * copies
        replies = self.page.evaluate("""async ([path, body, count]) =>
           Promise.all(Array.from({length:count}, async () => {
             const r = await fetch(path, {method:'POST', mode:'same-origin', redirect:'error',
               headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
             return [r.status, await r.json()];
           }))""", [path, body, copies])
        assert not self.failures and not self.scheduled
        return replies

    def reject(self, path, body):
        (code, result), = self.send_local(path, body)
        assert code in (403, 409), (path, code)
        assert not {"launch", "preview", "basedOn"}.intersection(result)
        return code

    def move(self, path, body, mode, *, copies=1):
        previous = self.origin
        replies = self.send_local(path, body, copies=copies)
        codes = sorted(code for code, _ in replies)
        assert codes == ([200, 409] if copies == 2 else [200]), codes
        for code, reply in replies:
            if code != 200:
                assert "launch" not in reply
        destination, = [reply for code, reply in replies if code == 200]
        assert set(destination) == {"launch"}
        url = urlsplit(destination["launch"])
        assert url.scheme == "http" and url.hostname == "127.0.0.1" and url.port
        assert url.path == "/stage-e-genui.html" and url.netloc != previous
        self.switch = True
        with self.page.expect_response("**"+API+"launch", timeout=180000) as connected:
            try:
                self.page.goto(destination["launch"], wait_until="commit", timeout=150000)
            except Exception:
                raise RuntimeError("Local handoff failed") from None
        assert connected.value.ok and self.origin == url.netloc and not self.failures
        self.allow.clear()
        desk = self.read(API+"workspaces")
        assert desk["projectShelf"]["mode"] == mode
        return desk, codes

    def back(self):
        active = self.read(API+"workspaces")["projectShelf"]
        self.move(RETURN, dict(session=active["session"]), "personal")

    def open_again(self, key, remaining):
        current = self.read(SHELF+"/"+key)
        assert current["remaining"] == remaining
        return self.move(REOPEN, dict(id=key, preview=current["preview"]), "project")[0]


def request(desk, first):
    shelf = desk["projectShelf"]
    assert shelf["mode"] == "project" and shelf["versioning"] is True
    return dict(goal=first["goal"], title=NAME, session=shelf["session"],
                capsuleSha256=first["capsule"], trial=first["offline"]["trial"])


def check_preview(w, body, original, expected, parent):
    (status, plan), = w.send_local(PREVIEW, body)
    assert status == 200, status
    assert set(plan) == set(original) | {"basedOn"}
    assert plan["basedOn"] == parent
    assert plan["title"] == NAME and plan["id"] != original["id"]
    assert plan["orders"] == plan["remaining"] == 1
    assert re.fullmatch("[0-9a-f]{64}", plan["preview"])
    for role in ("engineer", "reviewer"):
        assert plan[role] == original[role]
    assert sorted(plan["files"], key=lambda f: f["path"]) == [
        dict(path=p, size=len(v), sha256=baseline.digest(v)) for p, v in sorted(expected.items())]
    return plan


def check_parent(home, data, first, row):
    baseline.intact(home, data, first)
    assert baseline.ledger(data) == dict(development_orders=1, development_reuse=0, development_returns=0)
    receipt, = (data/"work/goals").glob("g-*/acceptance.json")
    assert receipt.parent.name == row["first"]["goal"]
    assert baseline.digest(receipt.read_bytes()) == row["firstFixtureReceipt"]


def scenario(app, home, browser, cli, versions, row):
    assert home.name.startswith(baseline.PREFIX) and not (home/".local/share/zhan").exists()
    first = baseline.make_case(versions, 0)
    source = home/"source"
    first.prepare(source)
    with baseline.session(app, home, browser, 1280, row["application"], home, watcher=LocalChecks) as w:
        original = baseline.launch_project(w, first, source, row)
        root = home/".local/share/zhan"
        data, = root.glob("zhan-projects-*/"+original["id"]+"/project")
        baseline.intact(home, data, first)
        (home/"reviewer-public.json").write_text(json.dumps(original["reviewer"]))
        assert cli("orders", "--data", data) == dict(limit=2, goals=[])
        gid = w.issue(first.wish)
        base = row["first"]
        baseline.receive(w, data, home, cli, original, first, gid, base, versions)
        body = request(w.read(API+"workspaces"), base)
        row["beforeAcceptance"] = w.reject(PREVIEW, body)
        assert not (data/"work/goals"/gid/"acceptance.json").exists()
        assert list(root.glob("zhan-projects-*/*/project")) == [data]
        # Never invoke this gate outside the verified disposable fixture.
        baseline.fixture_accept_once(w, home, data, row)
        assert w.posts.count("accept") == 1
        check_parent(home, data, first, row)
        expected = dict(id=original["id"], title=original["title"], goal=gid, trial=body["trial"],
                        capsuleSha256=body["capsuleSha256"], trialArchiveSha256=base["downloads"]["trial.zip"])
        prior = check_preview(w, body, original, versions["first"], expected)
        w.back()
        desk = w.open_again(original["id"], 1)
        fresh = request(desk, base)
        assert fresh["session"] != body["session"]
        row["oldPreview"] = w.reject(CREATE, dict(fresh, preview=prior["preview"]))
        plan = check_preview(w, fresh, original, versions["first"], expected)
        assert plan["id"] == prior["id"] and plan["preview"] != prior["preview"]
        submit = dict(fresh, preview=plan["preview"])
        row["changed"] = {}
        for key, value in (("title", NAME+"甲"), ("goal", "g-0000000000"),
                           ("trial", "0"*64), ("capsuleSha256", "0"*64), ("orders", 2)):
            assert submit.get(key) != value
            row["changed"][key] = w.reject(CREATE, dict(submit, **{key: value}))
        # Only the disposable project's independent original is briefly unavailable.
        # Do not alter the signed receipt, trial, work order or working copy.
        reference = data.parent/"reference/samples/README.md"
        assert reference.read_bytes() == versions["original"]["README.md"]
        held = reference.rename(home/"withheld-reference")
        try:
            row["missingReference"] = w.reject(CREATE, submit)
            assert not reference.exists()
        finally:
            held.rename(reference)
        assert list(root.glob("zhan-projects-*/*/project")) == [data]
        check_parent(home, data, first, row)
        plan = check_preview(w, fresh, original, versions["first"], expected)
        submit = dict(fresh, preview=plan["preview"])
        child, row["concurrentCreate"] = w.move(CREATE, submit, "project", copies=2)
        assert not child["workspaces"] and child["projectShelf"]["basedOn"] == expected
        assert child["projectShelf"]["title"] == NAME
        project, = root.glob("zhan-projects-*/"+plan["id"]+"/project")
        assert set(root.glob("zhan-projects-*/*/project")) == {data, project}
        for tree in (project/"samples", project.parent/"reference/samples"):
            first.check_tree(tree, trial=True)
        assert cli("orders", "--data", project) == dict(limit=1, goals=[])
        assert baseline.ledger(project) == dict(development_orders=0, development_reuse=0, development_returns=0)
        w.back()
        assert w.read(SHELF+"/"+original["id"])["remaining"] == 1
        reopened = w.open_again(plan["id"], 1)
        assert not reopened["workspaces"] and reopened["projectShelf"]["basedOn"] == expected
        assert not w.failures
        row["basedOn"] = expected
    check_parent(home, data, first, row)
    assert not list((project/"work/goals").glob("g-*"))
    assert baseline.ledger(project) == dict(development_orders=0, development_reuse=0, development_returns=0)
    row.update(parentRemaining=1, childRemaining=1, childOrders=0, fixtureReceipts=1, reuse=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    args = parser.parse_args()
    baseline.run(args.app.resolve(), args.out, args.revision, args.sha256, scenario)
