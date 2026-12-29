"""ZM-10 isolated desktop. Exercise public loopback requests, never signing or accepting."""
import argparse
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from test_zhan_idea_commission_baseline_qa import SPEC, digest, materials
from test_zhan_personal_start import desktop
from test_zhan_text_lifecycle import ledger

SHELF = "/project-shelf"
COMM = SHELF+"/commissions/"
IDEAS = "/deliberations"
DESK = "/workspaces"
DENIED = (403, 409)


class Client:
    def __init__(self, link, log):
        self.log = log
        self.connect(link)

    def connect(self, link):
        parts = urlsplit(link)
        assert parts.scheme == "http" and parts.hostname == "127.0.0.1" and parts.port
        assert parts.path == "/stage-e-genui.html" and not parts.query
        self.port = parts.port
        code, = parse_qs(parts.fragment)["launch"]
        self.call("/launch", dict(code=code))
        self.desk = self.call(DESK)
        self.shelf = self.desk["projectShelf"]
        return self.desk

    def exchange(self, path, body, *, start=None, lose=False):
        headers = {"Content-Type":"application/json", "Origin":f"http://127.0.0.1:{self.port}"}
        if path != "/launch":
            headers["Cookie"] = self.cookie
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=180)) as conn:
            conn.connect()
            if start:
                start.wait(timeout=15)
            conn.request("GET" if body is None else "POST", "/api/stage-e"+path,
                         None if body is None else json.dumps(body), headers)
            with conn.getresponse() as response:
                assert response.getheader("Cache-Control") == "no-store"
                if path == "/launch" and response.status == 200:
                    self.cookie = response.getheader("Set-Cookie").split(";", 1)[0]
                # No response body consumed and no handoff redeemed in the losing-client case.
                if lose and response.status == 200:
                    return 200, None
                return response.status, json.load(response)

    def call(self, path, body=None):
        code, result = self.exchange(path, body)
        assert code == 200, (path.split("/")[-1], code)
        return result

    def reject(self, label, path, body, *, scope=False):
        code, result = self.exchange(path, body)
        self.log[label] = code
        assert code in DENIED and "launch" not in result, (label, code)
        if scope:
            assert code == 409 and result.get("textScope") is True, label

    def move(self, op, body, mode):
        reply = self.call(SHELF+"/"+op, body)
        assert set(reply) == {"launch"}
        desk = self.connect(reply["launch"])
        assert self.shelf["mode"] == mode
        return desk

    def back(self):
        self.move("return", dict(session=self.shelf["session"]), "personal")

    def source(self, note):
        assert self.shelf["mode"] == "personal" and self.shelf["commission"] is True
        return dict(session=self.shelf["session"], topicId=note["id"], revision=note["revision"])

    def selection(self, note, key):
        return dict(self.source(note), id=key)

    def listing(self, note, plan, *, assigned=False):
        result = self.call(COMM+"projects", self.source(note))
        assert set(result) == {"items", "blocked"} and result["blocked"] == 0
        item, = result["items"]
        assert item == dict(id=plan["id"], title=plan["title"], sources=len(plan["files"]),
                            orders=1, remaining=0 if assigned else 1, assigned=assigned)
        return item

    def preview(self, note, plan):
        selection = self.selection(note, plan["id"])
        view = self.call(COMM+"preview", selection)
        assert set(view) == {"project", "topicId", "revision", "text", "textPlan"}
        assert (view["text"], view["topicId"], view["revision"]) == (SPEC["wish"], note["id"], note["revision"])
        assert view["textPlan"] == dict(before=SPEC["before"], after=SPEC["after"], matches={"README.md":1})
        project = view["project"]
        assert project["remaining"] == project["orders"] == 1
        for field in ("id", "title", "engineer", "reviewer"):
            assert project[field] == plan[field]
        assert sorted(project["files"], key=lambda f:f["path"]) == sorted(plan["files"],key=lambda f:f["path"])
        assert re.fullmatch("[a-f0-9]{64}", project["preview"])
        return dict(selection, preview=project["preview"])


def register(c, home, case, people, title):
    names = sorted(case.originals)
    form = dict(title=title, orders=1, **people, files=[
        dict(path=k, size=len(case.originals[k]), sha256=digest(case.originals[k])) for k in names])
    plan = c.call(SHELF+"/preview", dict(form=form))
    c.move("create", dict(form=form, preview=plan["preview"],
           contents=[b64encode(case.originals[k]).decode() for k in names]), "project")
    assert c.desk["workspaces"] == []
    data, = (home/".local/share/zhan").glob("zhan-projects-*/"+plan["id"]+"/project")
    c.back()
    return plan, data


def empty(data):
    assert not list((data/"work/goals").glob("g-*"))
    assert ledger(data) == dict(development_orders=0, development_returns=0, development_reuse=0)


def reappoint(c, key):
    plan = c.call(SHELF+"/"+key)
    desk = c.move("reopen", dict(id=key, preview=plan["preview"]), "project")
    assert not desk["workspaces"]
    seat, = [s for s in c.call("/constitution")["seats"] if s["id"] == "core.engineering"]
    path = "/members/"+seat["founder"]
    for action, attrs in (("release", {}), ("appoint", dict(seatId=seat["id"]))):
        current = c.call(path)["office"]
        assert action in current["actions"]
        c.call(path+"/office", dict(action=action, requestId="qa-"+action,
                                   version=current["version"], **attrs))
        now = c.call(path)["office"]
        assert now["version"] != current["version"]
        assert (now["current"] is None if action == "release" else now["current"]["id"] == seat["id"])
    c.back()


def scenario(app, home, cli, case, row):
    source = home/"source"
    case.prepare(source)
    # Disposable ordinary roles exist only to establish an ineligible project.
    roles = {}
    for role in ("engineer", "reviewer"):
        identity = cli("identity", "--role", role, "--member", "qa-"+role, "--family", "qa-"+role,
                       "--home", home/role)
        public = home/role/"public.json"
        assert identity == dict(role=role, public=str(public))
        roles[role] = json.loads(public.read_bytes())
    log = row["refusals"] = {}
    with desktop(app, home, row["application"], cold=False, default_data=True) as link:
        c = Client(link, log)
        ordinary, other = register(c, home, case, roles, "隔离测试账户 · 普通工程")
        local = c.call(SHELF+"/programs", dict(session=c.shelf["session"]))
        plan, data = register(c, home, case, local, case.title)
        key = plan["id"]
        empty(other)
        empty(data)
        def idea(label, text=case.wish, **fields):
            return c.call(IDEAS, dict(text=text, requestId="idea-"+label, **fields))
        note = idea("original")
        twin = idea("same")
        assert note["id"] != twin["id"]
        assert c.call(IDEAS+"/"+note["id"])["textRevisionReady"] is True
        row["eligibleBefore"] = c.listing(note, plan)
        c.reject("ordinary", COMM+"preview", c.selection(note, ordinary["id"]))
        invalid = idea("invalid", "先讨论名册的用途。")
        hidden = idea("hidden", hidePreview=True)
        missing = idea("absent", "把「没有这个术语甲乙丙」改成「示例」。")
        c.reject("invalid", COMM+"preview", c.selection(invalid, key), scope=True)
        c.reject("noHit", COMM+"preview", c.selection(missing, key), scope=True)
        c.reject("hidden", COMM+"preview", c.selection(hidden, key))
        for kind, attrs in (("revise", {"text":"只讨论。"}), ("pause", {}), ("withdraw", {}),
                            ("visibility", {"hidePreview":True})):
            item = idea(kind)
            pending = c.preview(item, plan)
            c.call(IDEAS+"/"+item["id"]+"/events", dict(kind=kind, requestId="change-"+kind,
                   expectedRevision=item["revision"], **attrs))
            c.reject(kind, COMM+"open", pending)
            empty(data)
        original = c.preview(note, plan)
        c.reject("sameTextWrongSource", COMM+"open", dict(original, topicId=twin["id"]))
        c.reject("clientQuota", COMM+"open", dict(original, orders=2))
        c.reject("clientText", COMM+"open", dict(original, text=case.wish))
        c.reject("wrongProject", COMM+"open", dict(original, id=ordinary["id"]))
        for marker in ("DEVELOPMENT_REVOKED", "GOVERNANCE_REVOKED"):
            pending = c.preview(note, plan)
            stop = data/"work"/marker
            stop.touch()
            try:
                c.reject(marker, COMM+"open", pending)
                empty(data)
            finally:
                stop.unlink()
        old = c.preview(note, plan)
        reappoint(c, key)
        c.reject("priorTermAndDesk", COMM+"open", dict(c.selection(note, key), preview=old["preview"]))
        empty(data)
        empty(other)
        assert not c.call(SHELF+"/follow-ups")["items"]
        assert c.call(SHELF+"/"+key)["remaining"] == 1
        assert c.call(IDEAS+"/"+note["id"]) == note
        row["beforeOpen"] = ledger(data)
        print("No orders or debit before explicit confirmation.", flush=True)
        submit = c.preview(note, plan)
        barrier = Barrier(2)
        def confirm():
            return c.exchange(COMM+"open", submit, start=barrier, lose=True)
        with ThreadPoolExecutor(max_workers=2) as threads:
            replies = list(threads.map(lambda _:confirm(), range(2)))
        row["openStatuses"] = sorted(r[0] for r in replies)
        assert row["openStatuses"] == [200, 409], row["openStatuses"]
        assert all(r is None if code == 200 else "launch" not in r for code, r in replies)
        row["successfulBodyConsumed"] = False
    assert row["application"]["exit"] == 0
    print("Two confirmations, dropped successful response, restarting same home.", flush=True)

    with desktop(app, home, row["restart"], cold=False, default_data=True) as link:
        c = Client(link, log)
        result = c.call(SHELF+"/follow-ups")
        assert result["blocked"] == 0
        assigned, = result["items"]
        assert assigned["id"] == key and assigned["topicId"] == note["id"] and not assigned["changed"]
        row["eligibleAfter"] = c.listing(note, plan, assigned=True)
        c.reject("alreadyAssigned", COMM+"open", dict(c.selection(note,key), preview=submit["preview"]))
        c.reject("spent", COMM+"preview", c.selection(twin, key))
        current = c.call(SHELF+"/"+key)
        assert current["remaining"] == 0
        goal, = (data/"work/goals").glob("g-*")
        opened = c.move("reopen", dict(id=key, preview=current["preview"], link=assigned["link"]), "project")
        assert opened["projectShelf"]["focusGoal"] == goal.name
        assert [g["id"] for g in opened["workspaces"]] == [goal.name]
        detail = c.call(DESK+"/"+goal.name)
        assert detail["development"]["original"] == case.wish
        assert detail["development"]["calls"] == [] and not detail["projectDelivery"]["accepted"]
        row["goal"] = goal.name
        row["recovered"] = True
    assert row["restart"]["exit"] == 0
    case.check_tree(source)
    case.check_tree(data/"samples")
    case.check_tree(data.parent/"reference/samples")
    empty(other)
    assert not list(data.rglob("acceptance.json"))
    assert ledger(data) == dict(development_orders=1, development_reuse=0, development_returns=0)
    row["afterReopen"] = ledger(data)
    row["accepted"] = False
    print("Same source and goal, one charge, no acceptance.", flush=True)


def run(app, out, revision, sha):
    assert not sys.flags.optimize and not out.exists() and not out.with_suffix(".partial.json").exists()
    os.umask(0o077)
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == sha
    with ZipFile(archive) as zipped:
        for entry in zipped.infolist():
            if not entry.is_dir():
                assert (app.parent.parent/entry.filename).read_bytes() == zipped.read(entry)
    case = materials()
    row = dict(revision=revision, package=sha, application={}, restart={})
    with TemporaryDirectory(prefix="zhan-commission-review-", dir="/tmp") as folder:
        home = Path(folder)
        env = dict(HOME=folder, TMPDIR=folder, PATH=os.defpath, LANG="C.UTF-8")
        def cli(*args):
            result = subprocess.run([sys.executable,"-IB",app,*args], capture_output=True, cwd=home,
                                    env=env, timeout=150)
            assert result.returncode == 0, (args[0], result.returncode)
            return json.loads(result.stdout)
        assert cli("check")["revision"] == revision
        try:
            scenario(app, home, cli, case, row)
        except Exception as exc:
            row["interrupted"] = type(exc).__name__
            out.with_suffix(".partial.json").write_text(json.dumps(row, ensure_ascii=False, indent=2)+"\n")
            raise
    out.write_text(json.dumps(row, ensure_ascii=False, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.app.resolve(), args.out, args.revision, args.sha256)
