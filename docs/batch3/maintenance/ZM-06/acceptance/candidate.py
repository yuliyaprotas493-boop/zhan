"""Owner UI and offline checks of a packaged local revision. No worker CLI or owner sign-off."""
import argparse
from base64 import b64decode
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect

from baseline import API, SHELF, LocalPage, begin, button, desktop, select
from cases import compare, digest, guide, reserved
from test_zhan_project_kit import details


@contextmanager
def session(app, home, browser, row, width):
    row["width"] = width
    with desktop(app, home, row, cold=False, default_data=True) as link:
        page = browser.new_page(viewport=dict(width=width, height=844), has_touch=width < 800,
                                is_mobile=width < 800, service_workers="block")
        try:
            watch = LocalPage(page, link)
            yield watch
            assert not watch.failures
        except Exception:
            if not page.is_closed() and "#" not in page.url:
                record_screen(page, row, "interrupted")
                print("interrupted", row["interrupted"], flush=True)
            raise
        finally:
            if not page.is_closed():
                page.close()
    assert row["exit"] == 0


def downloads(page, gid, home, row):
    action = details(page, gid)
    expect(action("签收本次交付")).to_be_visible(timeout=60000)
    record_screen(page, row, "delivery")
    for filename, pattern in (
            ("trial.zip", "下载完整试用副本|下载试用源码"),
            ("changes.zip", "下载修改前后文件"),
            ("proof.zip", "下载独审核对包")):
        if filename == "proof.zip":
            page.get_by_text("查看独审依据", exact=True).first.click()
        with page.expect_download(timeout=130000) as download:
            page.get_by_role("button", name=re.compile("^(" + pattern + ")$")).click(timeout=60000)
        download.value.save_as(home / filename)


def choose_folder(p, case, source):
    if not p.get_by_label("选择文本目录", exact=True).count():
        return select(p, case, source)
    p.get_by_label("项目名称", exact=True).fill(case.title)
    expect(p.get_by_label("工单上限", exact=True)).to_have_value("1")
    folder = p.get_by_label("选择文本目录", exact=True)
    folder.set_input_files(source)
    return sorted(folder.evaluate("""el=>Array.from(el.files, file=>
        [file.webkitRelativePath.split('/').slice(1).join('/'), file.size])"""))


def record_screen(page, row, name):
    row[name] = page.locator("body").inner_text().splitlines()
    row.setdefault("viewport", {})[name] = page.evaluate("""() => ({
      width:innerWidth, contentWidth:document.documentElement.scrollWidth
    })""")
    print("Recorded", name, row["viewport"][name], flush=True)


def create(watch, case, source, row):
    p = watch.page
    begin(watch, case)
    watch.allow.extend(("programs", "preview"))
    expect(p.get_by_label("工程作者公开身份", exact=True)).to_have_value("")
    expect(p.get_by_label("独审员公开身份", exact=True)).to_have_value("")
    p.get_by_text("本机文字修订", exact=True).click()
    record_screen(p, row, "scope")
    row["selected"] = choose_folder(p, case, source)
    with p.expect_response("**" + SHELF + "/preview", timeout=150000) as pv:
        button(p, "核对授权范围").click()
    assert pv.value.ok, pv.value.status
    view = pv.value.json()
    form = pv.value.request.post_data_json["form"]
    assert form["orders"] == 1 and form["title"] == case.title
    expected = [dict(path=k, size=len(v), sha256=digest(v)) for k, v in case.originals.items()]
    assert sorted(form["files"], key=lambda item: item["path"]) == sorted(expected, key=lambda item: item["path"])
    expect(button(p, "授权并新建工程")).to_be_visible(timeout=45000)
    assert watch.posts == ["launch", "deliberations", "programs", "preview"]
    assert set(form) == {"title", "orders", "files", "engineer", "reviewer"}
    for key in ("engineer", "reviewer"):
        assert form[key] == view[key] and set(view[key]) == {"family", "instance", "member", "public_key"}
        expect(p.get_by_text(view[key]["public_key"], exact=True)).to_be_visible()
    assert view["engineer"]["public_key"] != view["reviewer"]["public_key"]
    assert view["engineer"]["instance"] != view["reviewer"]["instance"]
    assert not list((source.parent / ".local/share/zhan").glob("zhan-projects-*/**/project"))
    record_screen(p, row, "authorization")
    sent = watch.change("授权并新建工程", "create")
    assert sent["form"] == form and sent["preview"] == view["preview"]
    assert {f["path"]: b64decode(c, validate=True)
            for f, c in zip(form["files"], sent["contents"], strict=True)} == case.originals
    return view


def prepare_issue(watch, case, row):
    p = watch.page
    record_screen(p, row, "home")
    with p.expect_response("**" + API + "personal-intake") as listing:
        button(p, "从个人空间选择").click()
    entry, = listing.value.json()["items"]
    ref = entry["ref"]
    assert re.fullmatch("[a-f0-9]{64}", ref)
    path = "**" + API + "personal-intake/" + ref
    dialog = p.get_by_role("dialog", name="从个人空间选择")
    with p.expect_response(path, timeout=90000) as preview:
        dialog.get_by_role("button", name=re.compile(re.escape(entry["title"]))).click()
    assert preview.value.ok, preview.value.status
    body = preview.value.json()
    assert body["text"] == case.wish and sorted(body["paths"]) == sorted(case.originals)
    assert body["remaining"] == 1 and "goalId" not in body
    expect(button(p, "交办这句话")).to_be_visible()
    row["confirmation"] = dialog.inner_text().splitlines()
    record_screen(p, row, "intake")
    assert watch.posts == ["launch"]
    return {"path": path, "ref": ref, "preview": body["preview"]}


def issue(watch, case, row, *, prepared=None):
    p = watch.page
    body = prepared if prepared is not None else prepare_issue(watch, case, row)
    ref, path = body["ref"], body["path"]
    watch.allow.append(ref)
    with p.expect_response(path, timeout=120000) as posted:
        button(p, "交办这句话").click()
    assert posted.value.ok, posted.value.status
    assert posted.value.request.post_data_json == {"preview": body["preview"]}
    gid = posted.value.json()["id"]
    assert re.fullmatch("g-[0-9a-f]{10}", gid) and watch.posts == ["launch", ref]
    p.close()
    row["issued"] = 1
    return gid


def resume(w, first, *, available=0):
    page = w.page
    button(page, "工程项目").click()
    with page.expect_response("**" + SHELF + "/" + first["id"], timeout=120000) as remaining:
        button(page, first["title"]).click()
    view = remaining.value.json()
    assert view["remaining"] == available and view["preview"] != first["preview"]
    for key in ("engineer", "reviewer", "files", "id", "orders", "title"):
        assert view[key] == first[key]
    assert w.change("确认打开工程", "reopen") == dict(id=view["id"], preview=view["preview"])


def await_delivery(stage, row):
    end = monotonic() + 480
    records = row["states"] = []
    before = []
    while monotonic() < end:
        paths = sorted(f.name for f in stage.glob("*.json"))
        if paths != before:
            records.append({"elapsedMs": int((monotonic() - end + 480) * 1000),
                            "added": sorted(set(paths) - set(before))})
            before = paths
            print(records[-1], flush=True)
        if "verification-report.json" in paths:
            report = json.loads((stage / "verification-report.json").read_bytes())
            if report["verdict"] != "PENDING":
                row["verdict"] = report["verdict"]
                assert report["verdict"] == "PASS" and all(report[key] is True for key in
                       ("task_passed", "integrity_passed", "automaticDeliveryCheck"))
                return
        sleep(1)
    raise TimeoutError("No final verification report")


def exercise(app, home, browser, cli, case, row, interrupt):
    source = home / "project"
    case.prepare(source)
    with session(app, home, browser, row["first"], 390) as watch:
        start = monotonic()
        view = create(watch, case, source, row)
        row["createMs"] = int(1000 * (monotonic() - start))
        project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
        row["before"] = cli("orders", "--data", project)
        assert row["before"] == dict(limit=1, goals=[])
        gid = issue(watch, case, row)
        stage = project / "work/goals" / gid
        assert not browser.contexts
        if not interrupt:
            await_delivery(stage, row)
            assert not browser.contexts
            row["closedPage"] = True
        else:
            deadline = monotonic() + 90
            while not (stage / "order-1.json").is_file() and monotonic() < deadline:
                sleep(0.1)
            assert (stage / "order-1.json").is_file()
            row["beforeStop"] = sorted(f.name for f in stage.glob("*.json"))
            assert "verification-report.json" not in row["beforeStop"]
    if interrupt:
        row["stopped"] = sorted(f.name for f in stage.glob("*.json"))
        assert "verification-report.json" not in row["stopped"]
    row["beforeRestart"] = cli("orders", "--data", project)
    assert len(row["beforeRestart"]["goals"]) == 1
    assert row["beforeRestart"]["goals"][0]["goal"] == gid
    assignment = digest((stage / "order-1.json").read_bytes())
    case.check_tree(source)
    with session(app, home, browser, row["restart"], 1280) as watch:
        resume(watch, view)
        assert assignment == digest((stage / "order-1.json").read_bytes())
        row["afterRestart"] = cli("orders", "--data", project)
        assert len(row["afterRestart"]["goals"]) == 1 and row["afterRestart"]["goals"][0]["goal"] == gid
        if interrupt:
            await_delivery(stage, row)
            watch.page.reload()
            expect(watch.page.get_by_text("任务", exact=True).first).to_be_visible(timeout=60000)
        watch.allow.extend(("trial-copy", "archive", "proof"))
        downloads(watch.page, gid, home, row)
        assert watch.posts == ["launch", "trial-copy", "archive", "proof"]
        row["downloads"] = {f: digest((home / f).read_bytes()) for f in
                            ("proof.zip", "changes.zip", "trial.zip")}
    verify(home, case, cli, gid, view, row)
    assert not (stage / "acceptance.json").exists()
    case.check_tree(source)
    row.update(ownerAccepted=False, sourceIntact=True)


def verify(home, case, cli, gid, view, row):
    reviewer = home / "review-public.json"
    reviewer.write_text(json.dumps(view["reviewer"]))
    args = ("--packet", home / "proof.zip", "--reviewer", reviewer)
    verdict = cli("verify", *args)
    assert verdict["goal"] == gid and verdict["package"] == row["downloads"]["changes.zip"]
    restored = home / "restored"
    trial = cli("trial", *args, "--source", home / "project", "--destination", restored)
    assert trial == dict(goal=gid, trial=verdict["trial"], sourceCount=len(case.originals),
                         changedCount=len(case.matches), trialArchiveSha256=row["downloads"]["trial.zip"])
    case.check_tree(restored, trial=True)
    row["offline"] = trial
    report = read_report(home / "proof.zip", gid, case, view, row)
    compare(case, home / "trial.zip", report)
    row["report"] = report

    changed = home / "unrelated"
    case.prepare(changed)
    unrelated = next(k for k in case.originals if k not in case.matches)
    (changed / unrelated).write_bytes(case.originals[unrelated] + b" ")
    refused = home / "bad-trial"
    out = cli("trial", *args, "--source", changed, "--destination", refused, refusal=True)
    assert not refused.exists() or not any(refused.iterdir())
    row["refusedUnrelatedSourceExit"] = out
    modified = home / "damaged.zip"
    with ZipFile(home / "proof.zip") as z, ZipFile(modified, "x") as clone:
        for member in z.infolist():
            data = z.read(member)
            if member.filename == "evidence.json":
                data += b" "
            clone.writestr(member, data)
    row["refusedDamagedProofExit"] = cli("verify", "--packet", modified,
                                        "--reviewer", reviewer, refusal=True)


def read_report(packet, gid, case, view, row):
    with ZipFile(packet) as z:
        assert len(z.namelist()) == len(set(z.namelist()))
        evidence = json.loads(z.read("evidence.json"))
        trial = json.loads(z.read("trial.json"))
        assert trial["original"] == case.wish and trial["goal"] == gid
        assert trial["submission"]["engineer"] == view["engineer"]
        assert trial["reviewer"] == view["reviewer"]
        assert evidence["requestOriginal"].encode() == z.read("trial.json")
        assert evidence["requestSHA256"] == digest(z.read("trial.json"))
        assert digest(z.read("changes.zip")) == row["downloads"]["changes.zip"]
        decision = json.loads(z.read("trial.decision"))["record"]
        assert decision["decision"] == "pass" and decision["evidence"] == digest(z.read("evidence.json"))
        report = json.loads(evidence["rawLogs"]["text-check.json"])
        assert report["sources"] == trial["sources"]
        assert trial["outputs"] == {"candidate/" + k: digest(case.expected[k]) for k in case.matches}
        receipts = [k for k in z.namelist() if k.startswith("review/") and k.endswith(".json")]
        assert receipts
        for receipt in receipts:
            assert json.loads(z.read(receipt))["public_key"] == view["reviewer"]["public_key"]
            assert z.read(receipt.removesuffix(".json") + ".sig")
        row["receiptCount"] = len(receipts)
        row["evidenceSha256"] = decision["evidence"]
    with ZipFile(packet.parent / "changes.zip") as z:
        for k in case.matches:
            assert z.read("修改前/" + k) == case.originals[k]
            assert z.read("修改后/" + k) == case.expected[k]
    return report


def run_case(app, sha, case, out, name, interrupt, *, scenario=exercise):
    if sys.flags.optimize:
        raise RuntimeError("Enable assertions")
    os.umask(0o077)
    if out.exists():
        raise FileExistsError(out)
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == sha
    with ZipFile(archive) as z:
        for entry in z.infolist():
            if not entry.is_dir():
                assert (app.parent.parent / entry.filename).read_bytes() == z.read(entry)
    row = dict(package=sha, manifest=digest((app.parent / "manifest.json").read_bytes()),
               case=name, first={}, restart={})
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = {"HOME": tmp, "TMPDIR": tmp, "PATH": os.defpath, "LANG": "C.UTF-8"}

        def cli(*args, refusal=False):
            r = run([sys.executable, "-IB", app, *args], env=env, cwd=home,
                    capture_output=True, timeout=150)
            if refusal:
                assert r.returncode == 1 and "操作未完成".encode() in r.stderr
                return r.returncode
            assert r.returncode == 0, (args[0], r.returncode)
            return json.loads(r.stdout)

        row["revision"] = cli("check")["revision"]
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["browser"] = browser.version
        try:
            scenario(app, home, browser, cli, case, row, interrupt)
        except Exception as exc:
            row["error"] = type(exc).__name__
            with out.open("x", encoding="utf-8") as fp:
                json.dump(row, fp, ensure_ascii=False, indent=2)
                fp.write("\n")
            raise
        finally:
            browser.close()
    with out.open("x", encoding="utf-8") as fp:
        json.dump(row, fp, ensure_ascii=False, indent=2)
        fp.write("\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("app", type=Path)
    cli.add_argument("archive_sha256")
    cli.add_argument("output", type=Path)
    cli.add_argument("--reserved", type=Path)
    cli.add_argument("--interrupt", action="store_true", help="Stop after issue, resume before completion")
    args = cli.parse_args()
    name = digest(args.reserved.read_bytes()) if args.reserved else "guide.json"
    run_case(args.app.resolve(strict=True), args.archive_sha256,
             reserved(args.reserved) if args.reserved else guide(), args.output, name, args.interrupt)
