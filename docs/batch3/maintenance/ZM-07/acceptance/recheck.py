"""Installed ZM-07 UI acceptance. All work starts at the personal page."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from continued import (API, HERE, SHELF, button, commission, compare, create, digest, downloads,
                       materials, observe, read_report, resume, state)
from test_zhan_project_switch import LocalPage, desktop

FROZEN = json.loads((HERE / "baseline-f43a604e.json").read_bytes())
MATERIALS_WISH = json.loads((HERE / "materials.json").read_bytes())["wish"]
OFFER = SHELF + "/continuation"
LIST = SHELF + "/continuations"
STOP = LIST + "/stop"
CONTINUE = "返回并继续办理"
DEFAULT = "确认返回个人空间"
NOTICE = "有续办记录，打开查看进展"


class Watch(LocalPage):
    def guard(self, route):
        # Parent already permits local GETs and the explicitly enabled /continue.
        # Only the nested stop operation needs one additional POST rule.
        req = route.request
        url = urlsplit(req.url)
        if (req.method == "POST" and url.scheme == "http" and url.netloc == self.origin
                and not url.query and not url.fragment and url.path == STOP
                and "stop" in self.allow and "stop" not in self.posts):
            self.posts.append("stop")
            return route.continue_()
        return super().guard(route)

    def give_back(self, offer):
        p = self.page
        previous = self.origin
        self.switch = True
        self.allow.append("continue")
        with p.expect_response("**" + API + "launch", timeout=210000) as launch:
            with p.expect_response("**" + SHELF + "/continue", timeout=190000) as sent:
                button(p, CONTINUE).click()
            assert sent.value.ok, sent.value.status
        body = sent.value.request.post_data_json
        assert set(body) == {"session", "preview"} and body["preview"] == offer["preview"]
        assert launch.value.ok and self.posts == ["launch"] and not self.failures
        assert self.origin == urlsplit(launch.value.url).netloc and self.origin != previous
        assert "#" not in p.url
        self.allow.clear()
        with socket.socket() as conn:
            conn.settimeout(1)
            assert conn.connect_ex(("127.0.0.1", int(previous.split(":")[1]))) != 0
        expect(button(p, "工程项目")).to_be_visible(timeout=60000)


@contextmanager
def session(app, home, browser, row):
    with desktop(app, home, row, cold=False, default_data=True) as link:
        page = browser.new_page(viewport=dict(width=1280, height=844), service_workers="block")
        try:
            w = Watch(page, link)
            yield w
            assert not w.failures
        finally:
            page.close()
    assert row["exit"] == 0


def choose_return(w, stage, sample, *, default=False):
    p = w.page
    button(p, "菜单与对话").click()
    with p.expect_response("**" + OFFER, timeout=120000) as reply:
        button(p, "返回个人空间").click()
    assert reply.value.ok
    offer = reply.value.json()["offer"]
    assert set(offer) == {"orders", "unfinished", "preview"}
    assert offer["orders"] == offer["unfinished"] == 1
    expect(button(p, CONTINUE)).to_be_visible()
    dialog = p.get_by_role("dialog", name="返回个人空间", exact=True)
    sample["choices"] = dialog.inner_text().splitlines()
    assert "默认停止工程并返回" in sample["choices"]
    assert "已交办 1 张工单，还有 1 张未收尾" in dialog.inner_text()
    assert dialog.get_by_role("button").all_inner_texts() == ["取消", DEFAULT, CONTINUE]
    sample["before"] = state(stage)
    assert "order-1.json" in sample["before"]["records"]
    assert "verification-report.json" not in sample["before"]["records"]
    if default:
        assert set(w.change(DEFAULT, "return")) == {"session"}
    else:
        w.give_back(offer)
    sample["choice"] = DEFAULT if default else CONTINUE
    sample["returned"] = state(stage)
    assert not sample["returned"]["userPaused"]
    assert "verification-report.json" not in sample["returned"]["records"]
    print("Returned", sample["choice"], sorted(sample["returned"]["records"]), flush=True)


def shelf(w, view, sample, *, watching):
    p = w.page
    expect(p.get_by_text(MATERIALS_WISH, exact=False).first).to_be_visible(timeout=60000)
    sample["personal"] = p.locator("body").inner_text().splitlines()
    assert (NOTICE in sample["personal"]) == watching
    with p.expect_response("**" + SHELF, timeout=120000) as reply:
        button(p, "工程项目").click()
    item, = reply.value.json()["items"]
    assert item["id"] == view["id"] and item["orders"] == 1
    assert sorted(item) == FROZEN["listingFields"]
    expect(button(p, view["title"])).to_be_visible(timeout=60000)
    return p.get_by_role("dialog", name="工程项目", exact=True)


def row_data(response, view):
    assert response.ok
    data = response.json()
    assert set(data) == {"items", "blocked"} and data["blocked"] == 0
    item, = data["items"]
    assert set(item) == {"id", "title", "revision", "orders", "returned", "phase"}
    assert (item["id"], item["title"], item["orders"]) == (view["id"], view["title"], 1)
    assert re.fullmatch("[a-f0-9]{64}", item["revision"])
    return item


def active(w, view, sample):
    p = w.page
    with p.expect_response("**" + LIST, timeout=150000) as first:
        panel = shelf(w, view, sample, watching=True)
    item = row_data(first.value, view)
    assert item["phase"] in ("queued", "working") and item["returned"] == 0
    card = panel.get_by_role("article", name=view["title"], exact=True)
    expect(card.get_by_role("status")).to_have_text(re.compile("待处理|办理中"), timeout=45000)
    expect(button(p, "停止续办")).to_be_visible()
    expect(card).to_contain_text("已交办 1 张，已有 0 张回件")
    sample["initial"] = panel.inner_text().splitlines()
    return panel, card, item


def completed(w, stage, view, sample):
    p = w.page
    origin = w.origin
    replies = []

    def received(response):
        if urlsplit(response.url).path == LIST:
            replies.append(response)

    p.on("response", received)
    panel, card, _ = active(w, view, sample)
    start = monotonic()
    sample["observations"] = []
    seen = None
    while monotonic() - start < 540:
        status = card.get_by_role("status").inner_text()
        files = sorted(f.name for f in stage.glob("*.json"))
        if (files, status) != seen:
            seen = files, status
            sample["observations"].append(dict(elapsedMs=round((monotonic() - start) * 1000),
                                               status=status, files=files))
            print(status, files, flush=True)
        if "有回件" in status:
            break
        assert status in ("办理中", "待处理")
        p.wait_for_timeout(1000)
    expect(card.get_by_role("status")).to_contain_text("有回件")
    expect(card).to_contain_text("已交办 1 张，已有 1 张回件")
    expect(button(p, "停止续办")).to_have_count(0)
    sample["final"] = panel.inner_text().splitlines()
    assert w.origin == origin and w.posts == ["launch"]
    assert len(replies) >= 2
    sample["polls"] = []
    for response in replies:
        item = row_data(response, view)
        sample["polls"].append([item["phase"], item["returned"]])
    assert sample["polls"][-1] == ["returned", 1]
    p.remove_listener("response", received)
    sample["beforeOpening"] = state(stage)
    report = json.loads((stage / "verification-report.json").read_bytes())
    assert report["verdict"] == "PASS" and all(report[k] is True for k in
           ("task_passed", "integrity_passed", "automaticDeliveryCheck"))
    assert not (stage / "acceptance.json").exists()
    print("Original order delivered in personal space", flush=True)


def reopen_delivery(w, stage, view, home, row):
    p = w.page
    with p.expect_response("**" + SHELF + "/" + view["id"], timeout=160000) as remaining:
        button(p, view["title"]).click()
    current = remaining.value.json()
    assert all(current[k] == view[k] for k in ("engineer", "reviewer", "files", "id", "orders", "title"))
    assert current["remaining"] == 0 and current["preview"] != view["preview"]
    row["remaining"] = current["remaining"]
    previous = w.origin
    with p.expect_response(lambda r: r.url.endswith(API + "workspaces") and
                           urlsplit(r.url).netloc != previous and r.ok, timeout=210000) as listing:
        assert w.change("确认打开工程", "reopen") == dict(id=view["id"], preview=current["preview"])
    scope = listing.value.json()["development"]
    assert scope["calls"] == 0 and scope["commissioned"] is True and scope["localText"] is True
    row["scopeOnReopen"] = {k: scope[k] for k in ("calls", "orders", "sources", "localText")}
    for name in ("order-1.json", "trial-1.json", "decision-1.json", "verification-report.json"):
        assert row["continued"]["beforeOpening"]["records"][name] == digest((stage / name).read_bytes())
    w.allow.extend(("trial-copy", "archive", "proof"))
    downloads(p, stage.name, home, row.setdefault("downloadScreen", {}))
    assert w.posts == ["launch", "trial-copy", "archive", "proof"]
    row["downloads"] = {name: digest((home / name).read_bytes())
                        for name in ("trial.zip", "changes.zip", "proof.zip")}


def verify(cli, stage, home, case, view, row):
    reviewer = home / "reviewer.json"
    reviewer.write_text(json.dumps(view["reviewer"]))
    result = cli("verify", "--packet", home / "proof.zip", "--reviewer", reviewer)
    assert result["goal"] == stage.name and result["package"] == row["downloads"]["changes.zip"]
    assert result["trial"] == json.loads((stage / "trial-1.json").read_bytes())
    row["report"] = read_report(home / "proof.zip", stage.name, case, view, row)
    compare(case, home / "trial.zip", row["report"])
    assert row["report"] == FROZEN["report"]
    with ZipFile(home / "proof.zip") as z:
        proof = json.loads(z.read("evidence.json"))
        assert "modelReview" not in proof and "逐字" in proof["reason"]
        assert row["receiptCount"] == 5
        row["audit"] = proof["reason"]
    row.update(trialEqual=True, trial=result["trial"])


def stop_work(w, view, stage, sample):
    panel, card, first = active(w, view, sample)
    w.allow.append("stop")
    with w.page.expect_response("**" + STOP, timeout=190000) as stopped:
        button(w.page, "停止续办").click()
    sent = stopped.value.request.post_data_json
    assert set(sent) == {"id", "revision", "session"}
    assert sent["id"] == view["id"] and sent["revision"] == first["revision"]
    final = row_data(stopped.value, view)
    assert final["phase"] == "stopped" and final["returned"] == 0
    expect(card.get_by_role("status")).to_have_text("已停止续办")
    expect(button(w.page, "停止续办")).to_have_count(0)
    sample["stopped"] = panel.inner_text().splitlines()
    fixed = sample["afterStop"] = state(stage)
    assert not fixed["userPaused"] and "verification-report.json" not in fixed["records"]
    sample["stopHold"] = observe(w, stage, fixed, 22)
    assert w.posts == ["launch", "stop"]
    print("Stopped via personal page", sorted(fixed["records"]), flush=True)


def exercise(app, browser, home, cli, case, row):
    source = home / "project"
    case.prepare(source)
    default = row["path"] == "stop"
    row["continued"] = {}
    with session(app, home, browser, row["first"]) as w:
        view = create(w, case, source, row)
        project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
        row["before"] = cli("orders", "--data", project)
        assert row["before"] == FROZEN["before"] == dict(limit=1, goals=[])
        gid = commission(w, case, row)
        assert row["textPlan"] == FROZEN["textPlan"] and row["selected"] == FROZEN["selected"]
        stage = project / "work/goals" / gid
        expect(button(w.page, "返回工作台")).to_be_visible(timeout=60000)
        row["task"] = w.page.locator("body").inner_text().splitlines()
        assert any("没有模型调用或外部费用" in s for s in row["task"])
        button(w.page, "返回工作台").click()
        end = monotonic() + 90
        while not (stage / "order-1.json").is_file() and monotonic() < end:
            w.page.wait_for_timeout(100)
        assignment = digest((stage / "order-1.json").read_bytes())
        if default:
            sample = row["default"] = {}
            choose_return(w, stage, sample, default=True)
            panel = shelf(w, view, sample, watching=False)
            sample["shelf"] = panel.inner_text().splitlines()
            assert sample["shelf"] == FROZEN["shelf"] and LIST not in w.reads
            sample["personalHold"] = observe(w, stage, sample["returned"], 22)
            assert w.posts == ["launch"]
        else:
            choose_return(w, stage, row["continued"])
            completed(w, stage, view, row["continued"])
            reopen_delivery(w, stage, view, home, row)
    if default:
        assert state(stage) == row["default"]["returned"]
        row["afterDefault"] = cli("orders", "--data", project)
        row["restart"] = {}
        with session(app, home, browser, row["restart"]) as w:
            sample = row["default"]
            sample["restartHold"] = observe(w, stage, sample["returned"], 6)
            assert NOTICE not in w.page.locator("body").inner_text()
            resume(w, view)
            assert digest((stage / "order-1.json").read_bytes()) == assignment
            choose_return(w, stage, row["continued"])
            stop_work(w, view, stage, row["continued"])
        fixed = row["continued"]["afterStop"]
        assert fixed == state(stage)
        row["coldStart"] = {}
        with session(app, home, browser, row["coldStart"]) as w:
            with w.page.expect_response("**" + LIST, timeout=150000) as response:
                panel = shelf(w, view, row["coldStart"], watching=True)
            item = row_data(response.value, view)
            assert item["phase"] == "stopped" and item["returned"] == 0
            expect(panel).to_contain_text("已停止续办")
            row["coldStart"]["shelf"] = panel.inner_text().splitlines()
            row["coldStart"]["hold"] = observe(w, stage, fixed, 8)
            assert w.posts == ["launch"]
        assert fixed == state(stage)
    else:
        verify(cli, stage, home, case, view, row)
    row["end"] = cli("orders", "--data", project)
    assert row["end"]["limit"] == 1 and [g["goal"] for g in row["end"]["goals"]] == [gid]
    assert (row["end"]["goals"][0]["stage"] == "completed") == (not default)
    assert sorted(stage.glob("order-*.json")) == [stage / "order-1.json"]
    assert digest((stage / "order-1.json").read_bytes()) == assignment
    for root in (source, project / "samples", project.parent / "reference/samples"):
        case.check_tree(root)
    assert not (stage / "acceptance.json").exists()
    row.update(ownerAccepted=False, sourcesIntact=True, orderSha256=assignment)


def main():
    if sys.flags.optimize:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("path", choices=["deliver", "stop"])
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
    assert digest((HERE / "materials.json").read_bytes()) == FROZEN["materials"]
    assert case.report() == FROZEN["report"]
    row = dict(package=args.sha256, manifest=digest((app.parent / "manifest.json").read_bytes()),
               materials=FROZEN["materials"], path=args.path, first={})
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
            exercise(app, browser, home, cli, case, row)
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
