"""Owner return acceptance for a disposable Linux project kit. No real accounts or orders."""
import argparse
from contextlib import closing, redirect_stderr
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import traceback
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

import test_zhan_project_kit as kit
import test_zhan_reuse_browser as reuse


WISH = "请在取件须知和帮助页都写明周六取件时间为上午九点到十一点，地址保持原样。"
FEEDBACK = "试用后发现上午开放时间不够醒目。请在两页都改用 09:00 至 11:00，并注明周日休息。"
CLOSE = "试读后还需确认节假日的安排，先退回本版，不再派工。"
FILES = ("pickup.md", "guide/help.txt")
SOURCE = {"pickup.md": "取件须知\n", "guide/help.txt": "自提帮助\n", "address.txt": "西门服务台\n"}
FIRST = {"pickup.md": "取件须知\n周六上午九点到十一点可取件。\n",
         "guide/help.txt": "自提帮助\n周六上午九点到十一点可取件。\n", "address.txt": "西门服务台\n"}
SECOND = {"pickup.md": "取件须知\n周六 09:00 至 11:00 可取件，周日休息。\n",
          "guide/help.txt": "自提帮助\n周六 09:00 至 11:00 可取件，周日休息。\n", "address.txt": "西门服务台\n"}
REVISE = "退回并安排修改"
ONLY = "仅退回本版"
SIGN = "签收本次交付"
DOWNLOAD = "下载修改前后文件"


def tree(folder):
    return {f.relative_to(folder).as_posix(): f.read_bytes().decode()
            for f in folder.rglob("*") if f.is_file()}


def audit(app, data, goals, returned):
    """After shutdown, count real orders and read the disposable ledger without writing to it."""
    result = kit.run(app, "orders", "--data", data)
    rows = result["goals"]
    assert result["limit"] == 2 and len(rows) == len(goals) and {r["goal"] for r in rows} == set(goals)
    assert all("request" not in r and "签收" not in r["stage"] for r in rows)
    assert {r["goal"] for r in rows if "本人已退回" in r["stage"]} == set(returned)
    root = data / "work/goals"
    assert not list(root.rglob("acceptance.json"))
    assert {p.parent.name for p in root.glob("g-*/order-*.json")} == set(goals)
    assert len(list(root.glob("g-*/order-*.json"))) == len(goals)
    registry, = (data / "organization/members").glob("*/registry.sqlite3")
    for path, query in ((registry, "SELECT count(*) FROM experiences"),
                        (root / ".requests.sqlite3", "SELECT count(*) FROM development_reuse")):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute(query).fetchone() == (0,)
    assert tree(data.parent / "source") == tree(data.parent / "originals") == SOURCE
    print("重查工单", len(goals), "本人退回", len(returned), "签收、经验、复用均为零，原件未变", flush=True)


def unchanged(app, submit_args, stage):
    p = subprocess.run([sys.executable, "-IB", app, "submit", *map(str, submit_args)],
                       capture_output=True, timeout=90)
    assert p.returncode != 0 and "本人退回的版本没有改动，不会再次送审。" in p.stderr.decode()
    assert not (stage / "trial-1.json").exists()
    print("原样重交被明确拒绝，未生成试用版", flush=True)


def deliver(app, base, gid, *, parent=None):
    stage = base / "data/work/goals" / gid
    kit.wait_for(stage / "order-1.json")
    edit, tested = base / ("edit-" + gid), base / ("tested-" + gid)
    engineer = reuse.actor(base, gid, "engineer")
    reviewer = reuse.actor(base, gid, "reviewer")
    order = reuse.step(app, "checkout", *engineer, "--destination", edit)
    assert order["original"] == WISH and order["round"] == 1 and order["previous"] is None
    assert "previouslyChangedTogether" not in order
    assert tree(edit) == (FIRST if parent else SOURCE)
    submit = [*engineer, "--order", order["order"], "--revision", edit,
              "--summary", "统一两处取件时间", "--why", "让取件时间便于查阅",
              "--accept", "两处均列出数字时间和周日休息" if parent else "两处均列出周六上午取件时段"]
    if parent:
        context = order["afterReturn"]
        assert context["goal"] == parent["gid"] and context["capsule"] == parent["capsule"]
        assert context["reason"] == FEEDBACK and context["receipt"] and context["outputs"]
        print("修改单领到上版全文、原话和退回意见", flush=True)
        unchanged(app, submit, stage)
    else:
        assert not order.get("afterReturn")
    line = "周六 09:00 至 11:00 可取件，周日休息。" if parent else "周六上午九点到十一点可取件。"
    for path in FILES:
        file = edit / path
        file.write_text(file.read_text().splitlines()[0] + "\n" + line + "\n")
    reuse.step(app, "submit", *submit)
    kit.wait_for(stage / "trial-1.json", 90)
    trial = reuse.step(app, "inspect", *reviewer, "--originals", base / "originals", "--destination", tested)
    assert trial["original"] == WISH and trial["round"] == 1
    assert trial.get("afterReturn") == order.get("afterReturn")
    expected = SECOND if parent else FIRST
    actual = tree(tested)
    assert actual == expected
    log = base / (gid + ".json")
    log.write_text(json.dumps(dict(expected=expected, observed=actual), ensure_ascii=False))
    try:
        verdict = reuse.step(app, "decide", *reviewer, "--trial", trial["trial"], "--tested", tested,
                             "--method", "独立原件复原，核对三个文件的完整内容和路径", "--log", log,
                             "--decision", "pass", "--reason", "两页时间表述均符合要求，地址未变")
    except (RuntimeError, BlockingIOError):
        # Print only flags and a fixed status. Temporary identities and files are discarded.
        stop = stage / "development-stop.json"
        reason = kit.read_json(stop).get("reason") if stop.is_file() else None
        allowed = ("authority", "budget", "unknown", "verification", "interrupted", "proposal")
        print("中止标记", reason if reason in allowed else stop.is_file(), "已生成",
              [name for name in ("decision-1.json", "approved-plan.json", "meta.json",
                                  "development-paused", "verification-report.json", "acceptance.json")
               if (stage / name).is_file()], flush=True)
        raise
    assert verdict["ownerAccepted"] is False and verdict["receiptsSigned"] >= 2
    path = stage / "verification-report.json"
    kit.wait_for(path, 120)
    until = time.monotonic() + 90
    while (report := kit.read_json(path)).get("verdict") == "PENDING" and time.monotonic() < until:
        time.sleep(.25)
    assert report["verdict"] == "PASS" and all(report[k] is True for k in
                                               ("automaticDeliveryCheck", "task_passed", "integrity_passed"))
    private = base / "data/work/private"
    # A file gets its own review and a second one with the complete team history.
    # The summary is written and reviewed once. Bind signatures to real writes.
    runtime = {}
    for path in private.glob("units/*/runtime/receipts/*.json"):
        raw = kit.read_json(path)
        assert raw["contract"] == "gen-runtime/1" and raw["status"] == "succeeded"
        assert raw["capabilityId"] == "fn.fs.write" and raw["invocationId"] == path.stem
        runtime[path.stem] = kit.sha(path.read_bytes())
    succeeded = set(runtime)
    fresh = succeeded - (parent["receipts"] if parent else set())
    reviewed = []
    for path in (private / "review-requests").glob("*.json"):
        request = kit.read_json(path)
        if request["trial"] == trial["trial"]:
            check = request["check"]
            iid = check["key"]["invocation_id"]
            assert check["key"]["goal_id"] == gid and check["receipt_sha256"] == runtime[iid]
            assert path.with_suffix(".sig").is_file()
            reviewed.append(iid)
    print("成功写入、对应签署、CLI 签署统计", len(fresh), len(reviewed), verdict["receiptsSigned"], flush=True)
    assert len(fresh) == 3 and set(reviewed) == fresh
    assert len(reviewed) == verdict["receiptsSigned"] == 5
    assert sorted(reviewed.count(iid) for iid in fresh) == [1, 2, 2]
    if parent:
        assert trial["trial"] != parent["trial"] and report["verifiedCapsule"] != parent["capsule"]
    print("独立试用、自动交付核验 PASS，本次新增成功写入回执", len(fresh), flush=True)
    return dict(gid=gid, trial=trial["trial"], capsule=report["verifiedCapsule"],
                receipts=succeeded, expected=expected)


def button(page, title):
    return page.get_by_role("button", name=title, exact=True)


def opened(page, gid):
    page.locator(f'[data-card-id="live-ws-{gid}"]').first.dblclick(timeout=30000)
    expect(page.get_by_role("dialog")).to_be_visible(timeout=30000)


def layout(page):
    sheet = page.get_by_role("dialog")
    expect(sheet).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert sheet.evaluate("""el => [el, ...el.querySelectorAll('.sheet-body')].every(
        box => box.scrollWidth <= box.clientWidth + 1)""")
    print("详情无横向溢出", page.viewport_size["width"], flush=True)


def trial_download(page, app, reviewer, out, version):
    out.mkdir()
    expect(button(page, SIGN)).to_be_visible(timeout=30000)
    for filename, title in (("changes.zip", DOWNLOAD), ("proof.zip", "下载独审核对包")):
        if filename == "proof.zip":
            page.get_by_text("查看独审依据", exact=True).first.click()
        with page.expect_download(timeout=90000) as download:
            button(page, title).click(timeout=30000)
        download.value.save_as(out / filename)
    digest = kit.sha((out / "changes.zip").read_bytes())
    proof = kit.run(app, "verify", "--packet", out / "proof.zip", "--reviewer", reviewer)
    assert proof["goal"] == version["gid"] and proof["trial"] == version["trial"] and proof["package"] == digest
    with ZipFile(out / "changes.zip") as z:
        for f in FILES:
            assert z.read("修改前/" + f) == SOURCE[f].encode()
            assert z.read("修改后/" + f) == version["expected"][f].encode()
    print("浏览器下载并核对两处内容、独审签名和工单，ZIP", digest, flush=True)
    return digest


def returned(page):
    expect(button(page, DOWNLOAD)).to_be_visible(timeout=30000)
    for title in (SIGN, "退回修改", REVISE, ONLY, reuse.ALLOW):
        expect(button(page, title)).to_have_count(0)
    layout(page)


def owner_return(page, version, *, revise):
    reason = FEEDBACK if revise else CLOSE
    button(page, "退回修改").click()
    box = page.locator("textarea:visible")
    box.fill(reason)
    assert box.input_value() == reason
    if not revise and button(page, REVISE).count():
        expect(button(page, REVISE)).to_be_disabled()
    layout(page)
    target = "/api/stage-e/workspaces/" + version["gid"] + "/return"
    with page.expect_response(lambda r: r.request.method == "POST" and urlsplit(r.url).path == target,
                              timeout=60000) as result:
        button(page, REVISE if revise else ONLY).click()
    response = result.value
    assert response.status == 200
    assert response.request.post_data_json == dict(action="revise" if revise else "close",
                                                 reason=reason, capsuleSha256=version["capsule"])
    view = response.json()
    assert view["id"] == version["gid"] and view["capsuleIntegrity"] == version["capsule"]
    state = view["projectDelivery"]
    assert state["accepted"] is False and not any(state.get(k) for k in ("learned", "handoffLearned", "pending"))
    event = state["ownerReturn"]
    assert event["status"] == "returned" and event["reason"] == reason and event["at"]
    print("退回操作", "安排修改" if revise else "仅退回本版", response.status, flush=True)
    if revise:
        assert re.fullmatch("g-[0-9a-f]{10}", event["nextGoal"]) and event["nextGoal"] != version["gid"]
        return event["nextGoal"]
    assert not event.get("nextGoal")


def exercise(app, base, browser):
    auth = {}
    for role in ("engineer", "reviewer"):
        public = kit.run(app, "identity", "--role", role, "--member", "fixture-" + role,
                         "--family", "test-" + role, "--home", base / role)["public"]
        assert Path(public).resolve().is_relative_to(base / role)
        auth[role] = public
    source, data = base / "source", base / "data"
    for folder in (source, base / "originals"):
        for name, text in SOURCE.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)
    with kit.serve(app, data, "--source", source, "--engineer", auth["engineer"],
                   "--reviewer", auth["reviewer"], "--orders", "2", timeout=150) as link:
        with kit.connected(browser, link, 390, allow=["goals"]) as (page, posts):
            first = kit.submit(page, WISH)
            assert posts == ["launch", "goals"]
        kit.wait_for(data / "work/goals" / first / "order-1.json", 90)
    with kit.serve(app, data, timeout=150) as link:
        initial = deliver(app, base, first)
        with kit.connected(browser, link, 1280, allow=["archive", "proof", "return"]) as (page, posts):
            opened(page, first)
            digest = trial_download(page, app, auth["reviewer"], base / "first", initial)
            second = owner_return(page, initial, revise=True)
            assert posts == ["launch", "archive", "proof", "return"]
        kit.wait_for(data / "work/goals" / second / "order-1.json", 90)
    audit(app, data, [first, second], [first])
    with kit.serve(app, data, timeout=150) as link:
        with kit.connected(browser, link, 360, allow=["archive"]) as (page, posts):
            opened(page, first)
            returned(page)
            with page.expect_download(timeout=90000) as download:
                button(page, DOWNLOAD).click()
            download.value.save_as(base / "again.zip")
            assert kit.sha((base / "again.zip").read_bytes()) == digest
            button(page, "查看修改单").click()
            expect(button(page, "查看上一版")).to_be_visible(timeout=30000)
            expect(page.get_by_role("dialog")).to_contain_text(FEEDBACK)
            layout(page)
            button(page, "查看上一版").click()
            expect(button(page, "查看修改单")).to_be_visible(timeout=30000)
            returned(page)
            assert posts == ["launch", "archive"]
        corrected = deliver(app, base, second, parent=initial)
    with kit.serve(app, data, timeout=150) as link:
        with kit.connected(browser, link, 360, allow=["archive", "proof", "return"]) as (page, posts):
            opened(page, first)
            returned(page)
            button(page, "查看修改单").click()
            expect(button(page, "查看上一版")).to_be_visible(timeout=30000)
            assert trial_download(page, app, auth["reviewer"], base / "second", corrected) != digest
            owner_return(page, corrected, revise=False)
            assert posts == ["launch", "archive", "proof", "return"]
    with kit.serve(app, data, timeout=150) as link:
        with kit.connected(browser, link, 1280) as (page, posts):
            opened(page, second)
            expect(page.get_by_role("dialog")).to_contain_text(CLOSE, timeout=30000)
            returned(page)
            expect(button(page, "查看修改单")).to_have_count(0)
            assert posts == ["launch"]
    audit(app, data, [first, second], [first, second])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app", type=Path, required=True)
    cli.add_argument("--sha256", required=True, help="expected SHA-256 of the sibling project ZIP")
    cli.add_argument("--chromium", default="/usr/bin/chromium")
    opts = cli.parse_args()
    os.umask(0o077)
    try:
        with TemporaryDirectory(prefix="zhan-owner-return-", dir="/tmp") as tmp, open(os.devnull, "w") as sink, redirect_stderr(sink):
            os.environ.clear()
            os.environ.update(HOME=tmp, TMPDIR=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8")
            app = opts.app.absolute()
            release = app.parent.parent
            assert kit.sha((release / (release.name + ".zip")).read_bytes()) == opts.sha256
            reuse.verify_install(app)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=opts.chromium, args=[
                    "--disable-background-networking", "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                try:
                    print("本机抛弃式测试夹具 Chromium", browser.version, flush=True)
                    exercise(app, Path(tmp), browser)
                finally:
                    browser.close()
    except Exception as error:
        # Never log private command output, a session URL, the page body or user data.
        site = [(Path(f.filename).name, f.name, f.lineno) for f in traceback.extract_tb(error.__traceback__)
                if Path(f.filename).name.startswith("test_zhan_")]
        sys.exit(f"隔离验收失败 {type(error).__name__} {site}")
