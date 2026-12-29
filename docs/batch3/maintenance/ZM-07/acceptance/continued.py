"""Observe the original stop-on-return path in an isolated f43a604e installation."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path.insert(0, str(HERE.parents[1] / "ZM-06/acceptance"))
from candidate import API, SHELF, await_delivery, button, create, downloads, read_report, resume, session
from cases import Case, compare, digest

PACKAGE = "17d131b5b4af0b9c49636907f9abd1391873a8087ab6b71ae337688ee67ea401"
SPEC = json.loads((HERE / "materials.json").read_bytes())


def materials():
    before, after = SPEC["before"].encode(), SPEC["after"].encode()
    originals, expected, matches = {}, {}, {}
    for name, meta in SPEC["files"].items():
        raw = subprocess.check_output(["git", "show", SPEC["revision"] + ":" + meta["path"]], cwd=ROOT)
        assert digest(raw) == meta["original"] and len(raw) == meta["size"]
        assert [raw[:i].count(b"\n") + 1 for i in meta["offsets"]] == meta["lines"]
        assert raw.count(before) == len(meta["offsets"])
        result = raw
        for pos in reversed(meta["offsets"]):
            assert raw[pos:pos + len(before)] == before
            result = result[:pos] + after + result[pos + len(before):]
        assert digest(result) == meta["expected"]
        originals[name], expected[name] = raw, result
        if meta["offsets"]:
            matches[name] = len(meta["offsets"])
    return Case(SPEC["title"], SPEC["wish"], originals, expected, matches)


def commission(w, case, row):
    p = w.page
    with p.expect_response("**" + API + "personal-intake") as listing:
        button(p, "从个人空间选择").click()
    entry, = listing.value.json()["items"]
    ref = entry["ref"]
    assert re.fullmatch("[a-f0-9]{64}", ref)
    path = "**" + API + "personal-intake/" + ref
    dialog = p.get_by_role("dialog", name="从个人空间选择")
    with p.expect_response(path, timeout=90000) as preview:
        dialog.get_by_role("button", name=re.compile(re.escape(entry["title"]))).click()
    assert preview.value.ok
    body = preview.value.json()
    assert body["text"] == case.wish and sorted(body["paths"]) == sorted(case.originals)
    assert body["remaining"] == 1 and "goalId" not in body
    assert body["textPlan"] == dict(before=SPEC["before"], after=SPEC["after"], matches=case.matches)
    expect(button(p, "交办这句话")).to_be_visible()
    row["confirmation"] = dialog.inner_text().splitlines()
    row["textPlan"] = body["textPlan"]
    assert w.posts == ["launch"]
    w.allow.append(ref)
    with p.expect_response(path, timeout=120000) as posted:
        button(p, "交办这句话").click()
    assert posted.value.ok and posted.value.request.post_data_json == {"preview": body["preview"]}
    gid = posted.value.json()["id"]
    assert re.fullmatch("g-[0-9a-f]{10}", gid) and w.posts == ["launch", ref]
    row["goal"] = gid
    return gid


def state(stage):
    return dict(records={f.name: digest(f.read_bytes()) for f in sorted(stage.glob("*.json"))},
                userPaused=(stage / "development-paused").exists())


def observe(w, stage, expected, seconds):
    start = monotonic()
    n = 0
    while True:
        assert state(stage) == expected
        n += 1
        if monotonic() - start >= seconds:
            return dict(elapsedMs=round((monotonic() - start) * 1000), identicalSamples=n)
        w.page.wait_for_timeout(1000)


def exercise(browser, app, home, case, cli, row):
    source = home / "project"
    case.prepare(source)
    with session(app, home, browser, row["first"], 1280) as w:
        p = w.page
        view = create(w, case, source, row)
        project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
        row["before"] = cli("orders", "--data", project)
        assert row["before"] == dict(limit=1, goals=[])
        gid = commission(w, case, row)
        stage = project / "work/goals" / gid
        expect(button(p, "返回工作台")).to_be_visible(timeout=60000)
        row["task"] = p.locator("body").inner_text().splitlines()
        button(p, "返回工作台").click()
        button(p, "菜单与对话").click()
        button(p, "返回个人空间").click()
        dialog = p.get_by_role("dialog", name="返回个人空间", exact=True)
        expect(button(p, "确认返回个人空间")).to_be_visible()
        row["options"] = dialog.inner_text().splitlines()
        assert dialog.get_by_role("button").all_inner_texts() == ["取消", "确认返回个人空间"]
        end = monotonic() + 90
        while not (stage / "order-1.json").is_file() and monotonic() < end:
            p.wait_for_timeout(100)
        row["beforeReturn"] = state(stage)
        assignment = row["beforeReturn"]["records"]["order-1.json"]
        assert "verification-report.json" not in row["beforeReturn"]["records"]
        assert set(w.change("确认返回个人空间", "return")) == {"session"}
        stopped = row["returned"] = state(stage)
        print("Stopped at", sorted(stopped["records"]), flush=True)
        assert "verification-report.json" not in stopped["records"] and not stopped["userPaused"]
        assert assignment == stopped["records"]["order-1.json"]
        expect(p.get_by_text(case.wish, exact=False).first).to_be_visible()
        row["personal"] = p.locator("body").inner_text().splitlines()
        with p.expect_response("**" + SHELF) as shelf:
            button(p, "工程项目").click()
        item, = shelf.value.json()["items"]
        assert item["id"] == view["id"]
        row["listingFields"] = sorted(item)
        expect(button(p, case.title)).to_be_visible()
        row["personalHold"] = observe(w, stage, stopped, 22)
        row["shelf"] = p.get_by_role("dialog", name="工程项目", exact=True).inner_text().splitlines()
        assert w.posts == ["launch"]
    assert state(stage) == stopped
    row["afterExit"] = cli("orders", "--data", project)
    assert [g["goal"] for g in row["afterExit"]["goals"]] == [gid]
    with session(app, home, browser, row["restart"], 1280) as w:
        row["restartHold"] = observe(w, stage, stopped, 6)
        row["restartPersonal"] = w.page.locator("body").inner_text().splitlines()
        resume(w, view)
        row["remainingOnReopen"] = 0  # resume checked preview, two public identities and remaining quota
        assert state(stage)["records"]["order-1.json"] == assignment
        await_delivery(stage, row)
        w.page.reload()
        expect(w.page.get_by_text("任务", exact=True).first).to_be_visible(timeout=60000)
        w.allow.extend(("trial-copy", "archive", "proof"))
        downloads(w.page, gid, home, row.setdefault("downloadScreen", {}))
        assert w.posts == ["launch", "trial-copy", "archive", "proof"]
        row["downloads"] = {name: digest((home / name).read_bytes())
                            for name in ("trial.zip", "changes.zip", "proof.zip")}
    row["afterDelivery"] = cli("orders", "--data", project)
    assert [g["goal"] for g in row["afterDelivery"]["goals"]] == [gid]
    assert sorted(stage.glob("order-*.json")) == [stage / "order-1.json"]
    assert state(stage)["records"]["order-1.json"] == assignment
    reviewer = home / "reviewer.json"
    reviewer.write_text(json.dumps(view["reviewer"]))
    result = cli("verify", "--packet", home / "proof.zip", "--reviewer", reviewer)
    assert result["goal"] == gid and result["package"] == row["downloads"]["changes.zip"]
    row["report"] = read_report(home / "proof.zip", gid, case, view, row)
    compare(case, home / "trial.zip", row["report"])
    for root in (source, project / "samples", project.parent / "reference/samples"):
        case.check_tree(root)
    assert not (stage / "acceptance.json").exists()
    row.update(ownerAccepted=False, sourcesIntact=True, trialEqual=True)


def main():
    if sys.flags.optimize:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.out.exists():
        raise FileExistsError(args.out)
    app = args.app.resolve()
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == PACKAGE
    with ZipFile(archive) as z:
        for member in z.infolist():
            if not member.is_dir():
                assert (app.parent.parent / member.filename).read_bytes() == z.read(member)
    case = materials()
    assert case.originals["README.md"] == (app.parent / "README.md").read_bytes()
    row = dict(package=PACKAGE, manifest=digest((app.parent / "manifest.json").read_bytes()),
               materials=digest((HERE / "materials.json").read_bytes()), first={}, restart={})
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = dict(HOME=tmp, TMPDIR=tmp, PATH=os.defpath, LANG="C.UTF-8")

        def cli(*options):
            r = subprocess.run([sys.executable, "-IB", app, *options], cwd=home, env=env,
                               capture_output=True, timeout=150)
            assert r.returncode == 0, (options[0], r.returncode)
            return json.loads(r.stdout)

        row["revision"] = cli("check")["revision"]
        assert row["revision"] == SPEC["revision"]
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["browser"] = browser.version
        try:
            exercise(browser, app, home, case, cli, row)
        finally:
            browser.close()
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(row, out, ensure_ascii=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
