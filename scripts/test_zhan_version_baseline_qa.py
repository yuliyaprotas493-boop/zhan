"""Installed ZM-09 baseline. Accept only a verified first fixture inside a new disposable home."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from test_zhan_project_switch import CREATE, SHELF, button, session
from test_zhan_text_lifecycle import TestPage as FixturePage, final, ledger, take

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "docs/batch3/maintenance/ZM-09/acceptance"
sys.path.insert(0, str(HERE.parents[1] / "ZM-06/acceptance"))
from candidate import read_report
from cases import Case, compare, digest

PACKAGE = "f366ad38383c95bd44f9512eaaac4030a489f9ca5f4c2e17a8e0b96347a8bc9e"
MATERIALS = "ff3adfd3bb2e29374001f52f67db79d148d227a61a6606779782cd57ab7a52e6"
SPEC = json.loads((HERE / "materials.json").read_bytes())
TITLE = "隔离测试账户 · 第一次打开时的常见疑问"
PREFIX = "zhan-disposable-version-"
CONFIRM = "确认已查看并签收当前版本？获准的经验会作为候选保留。"


def materials():
    assert digest((HERE / "materials.json").read_bytes()) == MATERIALS
    assert SPEC["title"] == TITLE and SPEC["limit"] == 2
    cases = {"original": (), "first": (0,), "independent": (1,), "cumulative": (1, 0)}
    versions = {label: {} for label in cases}
    for name, meta in SPEC["files"].items():
        raw = subprocess.check_output(["git", "show", SPEC["revision"] + ":" + meta["path"]], cwd=ROOT)
        for label, indices in cases.items():
            result = raw
            for i in indices:
                rule = SPEC["rules"][i]
                before, after = rule["before"].encode(), rule["after"].encode()
                assert raw.count(before) == int(name == rule["file"])
                if name != rule["file"]:
                    continue
                pos = rule["originalOffset"]
                assert raw[:pos].count(b"\n") + 1 == rule["originalLine"]
                assert result[pos:pos + len(before)] == before
                result = result[:pos] + after + result[pos + len(before):]
            assert meta["versions"][label] == dict(sha256=digest(result), size=len(result))
            versions[label][name] = result
    assert len({files["README.md"] for files in versions.values()}) == 4
    return versions


def make_case(versions, index, *, cumulative=False):
    rule = SPEC["rules"][index]
    assert not cumulative or index == 1
    initial = "first" if cumulative else "original"
    target = "cumulative" if cumulative else "independent" if index else "first"
    return Case(TITLE, rule["wish"], versions[initial], versions[target], {rule["file"]: 1})


def launch_project(w, case, source, row):
    p = w.page
    w.allow.extend(("programs", "preview"))
    button(p, "工程项目").click()
    button(p, "新建工程").click()
    button(p, "本机文字修订").click()
    p.get_by_label("项目名称", exact=True).fill(TITLE)
    p.get_by_label("工单上限", exact=True).fill("2")
    p.get_by_label("选择文本目录", exact=True).set_input_files(source)
    with p.expect_response("**" + SHELF + "/preview", timeout=150000) as preview:
        button(p, "核对授权范围").click()
    assert preview.value.ok
    view = preview.value.json()
    assert view["title"] == TITLE and view["orders"] == view["remaining"] == 2
    assert view["reviewer"]["member"] == "local-text-auditor"
    assert view["engineer"]["member"] == "local-text-editor"
    assert view["reviewer"]["public_key"] != view["engineer"]["public_key"]
    assert {f["path"]: f["sha256"] for f in view["files"]} == case.report()["sources"]
    expect(button(p, CREATE)).to_be_visible(timeout=60000)
    row["authorization"] = p.get_by_role("dialog", name="核对授权范围").inner_text().splitlines()
    assert w.change(CREATE, "create")["preview"] == view["preview"]
    return view


def intact(home, project, first):
    assert home.resolve().parent == Path("/tmp") and home.name.startswith(PREFIX)
    assert not home.is_symlink() and project.resolve().is_relative_to(home / ".local/share/zhan")
    assert project.name == "project"
    marker, = project.parent.glob("started-*.json")
    assert json.loads(marker.read_bytes())["title"] == TITLE
    for path in (home / "source", project / "samples", project.parent / "reference/samples"):
        first.check_tree(path)


def receive(w, project, home, cli, view, case, gid, row, versions):
    """Check real deliveries against frozen bytes, never deriving the expected file from the app."""
    stage = project / "work/goals" / gid
    row["goal"] = gid
    row["capsule"] = final(project, gid)
    assert not (stage / "acceptance.json").exists()
    w.detail(gid)
    p = w.page
    dialog = p.get_by_role("dialog")
    expect(dialog).to_contain_text(case.wish, timeout=60000)
    expect(button(dialog, "签收本次交付")).to_be_visible(timeout=60000)
    row["delivery"] = dialog.inner_text().splitlines()
    assert "没有模型调用或外部费用" in dialog.inner_text()
    kit = home / gid
    kit.mkdir()
    take(w, gid, "trial-copy", "下载完整试用副本", kit / "trial.zip")
    take(w, gid, "archive", "下载修改前后文件", kit / "changes.zip")
    p.get_by_text("查看独审依据", exact=True).first.click()
    take(w, gid, "proof", "下载独审核对包", kit / "proof.zip")
    row["downloads"] = {name: digest((kit / name).read_bytes())
                        for name in ("trial.zip", "changes.zip", "proof.zip")}
    with ZipFile(kit / "trial.zip") as trial:
        row["matchesVersion"] = {label: all(trial.read("project/" + k) == v for k, v in files.items())
                                 for label, files in versions.items()}
    args = ("--packet", kit / "proof.zip", "--reviewer", home / "reviewer-public.json")
    result = cli("verify", *args)
    assert result["goal"] == gid and result["package"] == row["downloads"]["changes.zip"]
    assert result["trial"] == json.loads((stage / "trial-1.json").read_bytes())
    row["report"] = read_report(kit / "proof.zip", gid, case, view, row)
    compare(case, kit / "trial.zip", row["report"])
    with ZipFile(kit / "proof.zip") as proof:
        assert "modelReview" not in json.loads(proof.read("evidence.json"))
    restored = kit / "restored"
    row["offline"] = cli("trial", *args, "--source", home / "source", "--destination", restored)
    assert row["offline"] == dict(goal=gid, trial=result["trial"], sourceCount=2, changedCount=1,
                                  trialArchiveSha256=row["downloads"]["trial.zip"])
    case.check_tree(restored, trial=True)
    print("Verified", gid, row["matchesVersion"], flush=True)


def fixture_accept_once(w, home, project, row):
    """Only this prechecked first packet, in this new account, may open a confirmation."""
    assert row["fixture"] == TITLE and not row["realUserAccepted"]
    first = row["first"]
    gid = first["goal"]
    intact(home, project, make_case(materials(), 0))
    assert ledger(project) == dict(development_orders=1, development_reuse=0, development_returns=0)
    stage, = (project / "work/goals").glob("g-*")
    assert stage.name == gid and not (stage / "acceptance.json").exists()
    assert first["matchesVersion"] == dict(first=True, independent=False, cumulative=False, original=False)
    assert first["offline"]["goal"] == gid and first["receiptCount"] > 0
    assert first["report"] == make_case(materials(), 0).report()
    assert not w.failures and "accept" not in w.posts and w.expected is None
    count = []

    def accept_fixture(dialog):
        if not count and dialog.type == "confirm" and dialog.message == CONFIRM:
            count.append(1)
            return dialog.accept()
        w.failures.append("unexpected confirmation")
        dialog.dismiss()

    p = w.page
    p.on("dialog", accept_fixture)
    try:
        response = w.send(f"workspaces/{gid}/accept", "签收本次交付")
    finally:
        p.remove_listener("dialog", accept_fixture)
    assert count == [1] and response.ok
    assert response.request.post_data_json == dict(capsuleSha256=first["capsule"])
    accepted = response.json()
    assert accepted["id"] == gid and accepted["capsuleIntegrity"] == first["capsule"]
    assert accepted["projectDelivery"]["accepted"] is True and not accepted["projectDelivery"]["pending"]
    expect(p.get_by_role("region", name="签收后的经验")).to_contain_text("已签收", timeout=60000)
    row["firstFixtureReceipt"] = digest((stage / "acceptance.json").read_bytes())
    row["afterFixture"] = p.get_by_role("dialog").inner_text().splitlines()
    row["actionsAfterFixture"] = p.get_by_role("dialog").get_by_role("button").all_inner_texts()
    print("Isolated fixture only, first version accepted", flush=True)


def baseline(app, home, browser, cli, versions, row):
    assert not (home / ".local/share/zhan").exists() and home.name.startswith(PREFIX)
    first, second = (make_case(versions, i) for i in range(2))
    source = home / "source"
    first.prepare(source)
    with session(app, home, browser, 1280, row["application"], home, watcher=FixturePage) as w:
        view = launch_project(w, first, source, row)
        project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
        intact(home, project, first)
        (home / "reviewer-public.json").write_text(json.dumps(view["reviewer"]))
        row["before"] = cli("orders", "--data", project)
        assert row["before"] == dict(limit=2, goals=[])
        gid = w.issue(first.wish)
        receive(w, project, home, cli, view, first, gid, row["first"], versions)
        fixture_accept_once(w, home, project, row)
        w.reopen()
        button(w.page, "记一件事").click()
        form = w.page.locator("form.wish-form:visible")
        expect(form).to_be_visible()
        row["nextForm"] = form.inner_text().splitlines()
        other = w.issue(second.wish)
        assert gid != other
        receive(w, project, home, cli, view, second, other, row["second"], versions)
        assert row["second"]["matchesVersion"] == dict(first=False, independent=True,
                                                      cumulative=False, original=False)
        assert w.expected is None and not w.failures and w.posts.count("accept") == 1
        row["operations"] = list(w.posts)
    row["end"] = cli("orders", "--data", project)
    assert row["end"]["limit"] == 2
    assert {g["goal"]: g["stage"] for g in row["end"]["goals"]} == {gid: "已签收", other: "completed"}
    assert ledger(project) == dict(development_orders=2, development_reuse=0, development_returns=0)
    receipt, = (project / "work/goals").glob("g-*/acceptance.json")
    assert receipt.parent.name == gid and digest(receipt.read_bytes()) == row["firstFixtureReceipt"]
    intact(home, project, first)
    row.update(originalsIntact=True, fixtureReceipts=1, secondAccepted=False)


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
    versions = materials()
    if revision == SPEC["revision"]:
        assert (app.parent / "README.md").read_bytes() == versions["original"]["README.md"]
    row = dict(package=sha256, manifest=digest((app.parent / "manifest.json").read_bytes()),
               fixture=TITLE, realUserAccepted=False, materials=MATERIALS, first={}, second={}, application={})
    with TemporaryDirectory(prefix=PREFIX, dir="/tmp") as tmp, sync_playwright() as pw:
        home = Path(tmp)
        assert home.resolve().parent == Path("/tmp") and not home.is_symlink() and not list(home.iterdir())
        env = dict(HOME=tmp, TMPDIR=tmp, PATH=os.defpath, LANG="C.UTF-8")

        def cli(*args):
            result = subprocess.run([sys.executable, "-IB", app, *args], cwd=home, env=env,
                                    capture_output=True, timeout=180)
            assert result.returncode == 0, (args[0], result.returncode)
            return json.loads(result.stdout)

        row["revision"] = cli("check")["revision"]
        assert row["revision"] == revision
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["browser"] = browser.version
        try:
            scenario(app, home, browser, cli, versions, row)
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
    run(args.app.resolve(), args.out, SPEC["revision"], PACKAGE, baseline)
