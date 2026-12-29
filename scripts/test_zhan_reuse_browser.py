"""Disposable project-kit automation only. No existing project, identity, browser or model."""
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


ORIGINAL = {"roster.md": "名册\n", "guide/help.txt": "帮助\n", "about.txt": "保持不动\n"}
CHANGED = ["guide/help.txt", "roster.md"]
EXPECTED = {p: text + kit.NEXT if p in CHANGED else text for p, text in ORIGINAL.items()}
ALLOW = "允许复用并送独审"
STOP = "停止复用"
WAITING = "已送独立审查，尚不能复用。"
ENABLED = "已通过独立审查，允许复用。"
DISABLED = "已停止复用，以后派工时不再参考。"


def verify_install(app):
    """Check the sibling release ZIP and extracted files before running start.py."""
    folder = app.parent.parent
    assert app == folder / "zhan-project/start.py" and app.resolve(strict=True) == app
    archive = folder / (folder.name + ".zip")
    digest, filename = archive.with_suffix(".sha256").read_text().split()
    assert filename == archive.name and kit.sha(archive.read_bytes()) == digest
    with ZipFile(archive) as z:
        files = {p.relative_to(folder).as_posix() for p in app.parent.rglob("*") if not p.is_dir()}
        assert sorted(files) == sorted(z.namelist())
        for name in files:
            path = folder / name
            assert path.resolve() == path and path.is_file() and path.read_bytes() == z.read(name)
    check = kit.run(app, "check")
    assert check["mode"] == "linux-project-v1" and check["revision"] == kit.read_json(app.parent / "manifest.json")["revision"]
    print("已核对 ZIP、解压内容和本机项目包版本", check["revision"], flush=True)


def serve(label, app, data, *args):
    """Time only this test's Linux child main thread. Never log the link or PID."""
    start = time.monotonic()

    def progress(phase, pid):
        wall = time.monotonic() - start
        try:
            run, queued, _ = map(int, Path(f"/proc/{pid}/schedstat").read_text().split())
            timing = f"主线程运行 {run/1e9:.2f} 秒，排队 {queued/1e9:.2f} 秒"
        except (OSError, ValueError):
            timing = "系统未提供线程调度计时"
        print(label, phase, f"共 {wall:.2f} 秒", timing, flush=True)

    return kit.serve(app, data, *args, timeout=150, progress=progress)


def issue(browser, link, data, text):
    with kit.connected(browser, link, 1280, allow=["goals"]) as (page, posts):
        # The welcome button disappears after the first order. Use the persistent dock.
        page.get_by_role("button", name="记一件事", exact=True).click()
        page.locator("textarea:visible").fill(text)
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/goals"),
                                  timeout=60000) as sent:
            page.get_by_role("button", name="交给绽", exact=True).click()
        assert sent.value.ok and sent.value.request.post_data_json["text"] == text
        gid = sent.value.json()["id"]
        assert re.fullmatch("g-[a-f0-9]{10}", gid)
        assert posts == ["launch", "goals"]
    kit.wait_for(data / "work/goals" / gid / "order-1.json")
    return gid


def actor(base, gid, role):
    return ["--data", base / "data", "--home", base / role, "--goal", gid]


def step(app, action, *args):
    """Preserve the exit status, but never print the command, response or stderr."""
    result = subprocess.run([sys.executable, "-IB", app, action, *map(str, args)], capture_output=True, timeout=270)
    print(action, "退出状态", result.returncode, flush=True)
    if result.returncode:
        raw = result.stderr.decode(errors="replace")
        frames = re.findall(r', line (\d+), in ([a-zA-Z_][a-zA-Z_0-9]*|<module>)$', raw, re.M)
        print("错误字节", len(result.stderr), "摘要", kit.sha(result.stderr), "位置", frames, flush=True)
        if result.stderr == "有操作正在进行。请稍后核对当前状态。\n".encode():
            raise BlockingIOError
        raise RuntimeError(raw)
    return json.loads(result.stdout[result.stdout.index(b"{"):])


def checkout(app, base, gid, dest, text, *, hints=False):
    out = base / dest
    ref = kit.read_json(base / "data/work/goals" / gid / "order-1.json")
    assert re.fullmatch("[a-f0-9]{64}", ref)
    ticket = base / "engineer" / (ref + ".order")
    had_ticket = ticket.exists()
    # The CLI takes a nonblocking shared lock. Retry only a reported busy lock
    # before any copy has been made, never an unknown or partially completed action.
    for attempt in range(3):
        try:
            order = step(app, "checkout", *actor(base, gid, "engineer"), "--destination", out)
            break
        except (BlockingIOError, RuntimeError) as error:
            print("领件失败，副本存在", out.exists(), "领件记录原有、现有", had_ticket, ticket.exists(), flush=True)
            if (not isinstance(error, BlockingIOError) or out.exists()
                    or had_ticket != ticket.exists() or attempt == 2):
                raise
            print("领件时工单仍在交接，等待解锁。", flush=True)
            time.sleep(.5)
    assert order["original"] == text and order["round"] == 1 and order["previous"] is None
    assert order["files"] == len(ORIGINAL) and {p: (out / p).read_text() for p in ORIGINAL} == ORIGINAL
    fields = {"order", "original", "round", "previous", "files"}
    if hints:
        fields.update(("previouslyChangedTogether", "guidance"))
        assert order["previouslyChangedTogether"] == [CHANGED]
        assert order["guidance"] == "若本次涉及其中一份，请核对同组文件。共同修改不能证明依赖，不要据此扩大修改范围。"
    assert set(order) == fields
    return order["order"]


def deliver(app, base, gid):
    stage = base / "data/work/goals" / gid
    order = checkout(app, base, gid, "edit", kit.GOAL)
    for p in CHANGED:
        (base / "edit" / p).write_text(EXPECTED[p])
    kit.run(app, "submit", *actor(base, gid, "engineer"), "--order", order, "--revision", base / "edit",
            "--summary", "两处说明补充姓名查找", "--why", "说明如何查找和恢复名单", "--accept", "两处均说明输入和清空")
    kit.wait_for(stage / "trial-1.json")
    reviewer = actor(base, gid, "reviewer")
    tested = base / "tested"
    trial = kit.run(app, "inspect", *reviewer, "--originals", base / "source", "--destination", tested)
    actual = {p: (tested / p).read_text() for p in ORIGINAL}
    assert trial["original"] == kit.GOAL and trial["round"] == 1 and actual == EXPECTED
    log = base / "observed.json"
    log.write_text(json.dumps(dict(expected=EXPECTED, actual=actual), ensure_ascii=False))
    try:
        result = step(app, "decide", *reviewer, "--trial", trial["trial"], "--tested", tested,
                      "--method", "逐字核对三份夹具", "--log", log, "--decision", "pass", "--reason", "两处追加，第三份不变")
    except (RuntimeError, BlockingIOError, subprocess.TimeoutExpired):
        # A decision may already have been signed. Report only stage flags, never retry it.
        flags = ("decision-1.json", "approved-plan.json", "meta.json", "development-paused", "development-stop.json")
        print("独审中断时已存在", [name for name in flags if (stage / name).exists()], flush=True)
        if (stage / "development-stop.json").is_file():
            reason = kit.read_json(stage / "development-stop.json").get("reason")
            print("停止类别", reason if reason in ("interrupted", "authority", "verification", "unknown") else "其他", flush=True)
        raise
    assert result["ownerAccepted"] is False and result["receiptsSigned"] > 0
    path = stage / "verification-report.json"
    kit.wait_for(path, 120)
    until = time.monotonic() + 80
    while (report := kit.read_json(path)).get("verdict") == "PENDING" and time.monotonic() < until:
        time.sleep(.25)
    assert report["verdict"] == "PASS" and all(report[k] is True for k in
                                              ("task_passed", "integrity_passed", "automaticDeliveryCheck"))
    assert not (stage / "acceptance.json").exists()
    print("临时工程交付核验通过，尚未签收。", flush=True)
    return trial["trial"], report["verifiedCapsule"]


def change(page, gid, capsule, title, action, status, revision=None):
    path = "/api/stage-e/workspaces/" + gid + ("/accept" if action == "accept" else "/learning")
    with page.expect_response(lambda r: r.request.method == "POST" and urlsplit(r.url).path == path,
                              timeout=60000) as result:
        page.get_by_role("button", name=title, exact=True).click()
    response = result.value
    payload = dict(capsuleSha256=capsule)
    if revision:
        payload.update(action=action, revision=revision)
    assert response.status == 200 and response.request.post_data_json == payload
    view = response.json()
    assert view["id"] == gid and view["capsuleIntegrity"] == capsule
    state = view["projectDelivery"]
    assert state["accepted"] is True and not state["pending"] and state["handoffLearned"] == 2
    item = state["learning"]
    assert item["status"] == status and item["revision"] != revision
    return item["revision"]


def accept_and_allow(app, base, browser, link, gid, reviewer, trial, capsule):
    """Only this page may accept a dialog, once, after checking the actual downloads."""
    origin = urlsplit(link)
    assert origin.scheme == "http" and origin.hostname == "127.0.0.1"
    page = browser.new_page(viewport={"width": 1280, "height": 844}, service_workers="block")
    page.set_default_timeout(30000)
    path = "/api/stage-e/workspaces/" + gid + "/"
    allowed = ["/api/stage-e/launch", path + "archive", path + "proof", path + "accept", path + "learning"]
    errors = []
    checked = accepted = False

    def guard(route):
        req = route.request
        url = urlsplit(req.url)
        if (url.scheme == origin.scheme and url.netloc == origin.netloc
                and "token=" not in req.url and "#launch=" not in req.url):
            if req.method in ("GET", "HEAD"):
                return route.continue_()
            if req.method == "POST" and allowed and url.path == allowed[0] and (
                    url.path != path + "accept" or accepted):
                allowed.pop(0)
                return route.continue_()
        errors.append("unexpected request")
        return route.abort()

    def dialog(d):
        nonlocal accepted
        if (checked and not accepted and d.type == "confirm"
                and d.message == "确认已查看并签收当前版本？获准的经验会作为候选保留。"):
            accepted = True
            return d.accept()
        errors.append("unexpected dialog")
        d.dismiss()

    page.route("**/*", guard)
    page.on("dialog", dialog)
    page.on("pageerror", lambda _: errors.append("page error"))
    try:
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/launch")) as ticket:
            page.goto(link)
        assert ticket.value.ok
        expect(page.get_by_text("任务", exact=True).first).to_be_visible(timeout=30000)
        assert "#" not in page.url
        kit.downloads(page, gid, base)
        assert not page.get_by_role("button", name=ALLOW).count()
        proof = kit.run(app, "verify", "--packet", base / "proof.zip", "--reviewer", reviewer)
        assert proof["goal"] == gid and proof["trial"] == trial and proof["package"] == kit.sha((base / "changes.zip").read_bytes())
        with ZipFile(base / "changes.zip") as archive:
            for p in CHANGED:
                assert archive.read("修改前/" + p) == ORIGINAL[p].encode()
                assert archive.read("修改后/" + p) == EXPECTED[p].encode()
        checked = True
        rev = change(page, gid, capsule, "签收本次交付", "accept", "available")
        section = page.get_by_role("region", name="签收后的经验")
        expect(section).to_contain_text("还没有允许复用。", timeout=30000)
        expect(section).to_contain_text("其中 2 条来自工程交接和独审记录", timeout=30000)
        receipt = base / "data/work/goals" / gid / "acceptance.json"
        signed = receipt.read_bytes()
        waiting = change(page, gid, capsule, ALLOW, "allow", "waiting", rev)
        expect(section).to_contain_text(WAITING, timeout=30000)
        assert accepted and not allowed and not errors
        print("临时本人核对下载包、签收并允许复用，仍待独审。", flush=True)
        data = base / "data"
        row, = kit.run(app, "orders", "--data", data)["goals"]
        assert row["goal"] == gid and re.fullmatch("[0-9a-f]{64}", row["request"])
        args = [*actor(base, gid, "reviewer"), "--request", row["request"]]
        preview = kit.run(app, "confirm-links", *args)
        assert preview == dict(request=row["request"], files=CHANGED, submitted=False)
        assert kit.run(app, "orders", "--data", data)["goals"] == [row]
        expect(section).to_contain_text(WAITING, timeout=30000)
        assert kit.run(app, "confirm-links", *args, "--confirm") == dict(preview, submitted=True)
        expect(section).to_contain_text(ENABLED, timeout=60000)
        assert receipt.read_bytes() == signed and not errors
        print("独审预览未签署，确认共同修改后 V9 已启用。", flush=True)
        return receipt, signed, waiting
    finally:
        page.close()


def records(data, gid, signed):
    """Only the temporary project's C records, after the server has closed."""
    path, = (data / "organization/members").glob("*/registry.sqlite3")
    assert path.is_file() and path.resolve() == path
    receipt = json.loads(signed)
    ids = [*receipt["experience"].values(), *receipt["authorExperience"].values()]
    assert len(ids) == len(set(ids)) == 5
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        facts = db.execute("SELECT * FROM responsibility_facts WHERE goal_ref=? ORDER BY fact_id", (gid,)).fetchall()
        rows = db.execute("SELECT * FROM experiences WHERE experience_id IN (?,?,?,?,?) ORDER BY experience_id",
                          ids).fetchall()
        review, = db.execute("SELECT * FROM experience_reviews WHERE experience_id IN (?,?,?,?,?)", ids)
        assert len(rows) == 5 and review["decision"] == "confirm"
        assert review["evidence_fact_id"] in {f["fact_id"] for f in facts}
        confirmed, = [row for row in rows if row["status"] == "confirmed"]
        assert confirmed["experience_id"] == review["experience_id"]
        assert "handoff.engineering" in json.loads(confirmed["applies_to_json"])
        assert sum(row["status"] == "candidate" for row in rows) == 4
        return facts, rows, review


def revisit(browser, link, gid, capsule):
    with kit.connected(browser, link, 1280) as (page, posts):
        page.set_default_timeout(30000)
        page.get_by_role("button", name="菜单与对话").click()
        page.get_by_role("button", name="成员名册", exact=True).click()
        roster = page.get_by_role("region", name="成员与职责")
        profile = page.get_by_role("region", name="成员档案")
        handoff = profile.get_by_role("region", name="签收后的交接")

        def member(name):
            roster.get_by_role("searchbox", name="按姓名筛选成员").fill(name)
            expect(roster).to_contain_text("找到 1 条匹配记录", timeout=30000)
            with page.expect_response(lambda r: "/api/stage-e/members/" in r.url) as result:
                roster.get_by_role("button", name=name, exact=True).click()
            assert result.value.ok
            row = result.value.json()
            expect(profile).to_contain_text("现任" + name, timeout=30000)
            assert row["current"] == row["history"] == []
            return row

        engineer = member("首席工程师")
        assert "handoffs" not in engineer and engineer["experiences"] == dict(candidate=0, confirmed=0)
        expect(handoff).to_have_count(0)
        page.get_by_role("button", name="返回成员名册").click()
        knowledge = member("知识总管")
        assert knowledge["handoffs"] == [dict(goalId=gid, role="knowledge", status="candidate")]
        assert knowledge["experiences"] == dict(candidate=1, confirmed=0)
        expect(handoff).to_contain_text("独审与试用记录", timeout=30000)
        expect(handoff).to_contain_text("候选经验，尚未确认。")
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/workspaces/" + gid)) as result:
            handoff.get_by_role("button", name="查看交接的原任务").click()
        assert result.value.ok
        view = result.value.json()
        assert view["id"] == gid and view["capsuleIntegrity"] == capsule and view["text"] == kit.GOAL
        assert view["projectDelivery"]["accepted"] and view["projectDelivery"]["learning"]["status"] == "disabled"
        sheet = page.get_by_role("dialog", name="详情")
        expect(sheet).to_contain_text(kit.GOAL, timeout=30000)
        expect(sheet.get_by_role("region", name="签收后的经验")).to_contain_text(DISABLED, timeout=30000)
        assert posts == ["launch"]


def exercise(app, base, browser):
    auth = {}
    for role in ("engineer", "reviewer"):
        result = kit.run(app, "identity", "--role", role, "--member", "fixture-" + role,
                         "--family", "test-" + role, "--home", base / role)
        auth[role] = result["public"]
    source, data = base / "source", base / "data"
    for name, text in ORIGINAL.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(text)
    with serve("开项", app, data, "--source", source, "--engineer", auth["engineer"],
               "--reviewer", auth["reviewer"], "--orders", "3") as link:
        gid = issue(browser, link, data, kit.GOAL)
        trial, capsule = deliver(app, base, gid)
    with serve("签收", app, data) as link:
        receipt, signed, rev = accept_and_allow(app, base, browser, link, gid, auth["reviewer"], trial, capsule)
    before = records(data, gid, signed)
    second = "补充名册中的重名查找说明。"
    with serve("启用后派工", app, data) as link:
        active = issue(browser, link, data, second)
        order = checkout(app, base, active, "active", second, hints=True)
        print("新单领件只提醒两份曾共同修改的文件。", flush=True)
    with serve("停用", app, data) as link:
        with kit.connected(browser, link, 1280, allow=["learning"]) as (page, posts):
            # Signed orders no longer have a “查看交付” shortcut.
            card = page.locator(f'[data-card-id="live-ws-{gid}"]').first
            card.click()
            expect(card).to_contain_text("签收已记录", timeout=30000)
            card.dblclick()
            section = page.get_by_role("region", name="签收后的经验")
            expect(section).to_contain_text(ENABLED, timeout=30000)
            change(page, gid, capsule, STOP, "stop", "disabled", rev)
            expect(section).to_contain_text(DISABLED, timeout=30000)
            assert posts == ["launch", "learning"]
        assert checkout(app, base, active, "again", second) == order
    third = "在帮助页说明如何查看完整名单。"
    with serve("停用后派工", app, data) as link:
        future = issue(browser, link, data, third)
        assert len({gid, active, future}) == 3
        checkout(app, base, future, "future", third)
    assert records(data, gid, signed) == before and receipt.read_bytes() == signed
    assert {p: (source / p).read_text() for p in ORIGINAL} == ORIGINAL
    print("停用后同单重领和新单领件均无提醒，原签收和原件未变。", flush=True)
    with serve("查阅名册", app, data) as link:
        revisit(browser, link, gid, capsule)
    assert records(data, gid, signed) == before and receipt.read_bytes() == signed
    print("名册检索知识总管，候选交接返回已签收的首单。首单责任、经验与复核凭据未变。", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app", type=Path, required=True)
    cli.add_argument("--chromium", default="/usr/bin/chromium")
    opts = cli.parse_args()
    os.umask(0o077)
    try:
        with TemporaryDirectory(prefix="zhan-reuse-") as tmp, open(os.devnull, "w") as sink, redirect_stderr(sink):
            os.environ.clear()
            os.environ.update(HOME=tmp, TMPDIR=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8")
            app = opts.app.absolute()
            verify_install(app)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=opts.chromium, args=[
                    "--disable-background-networking", "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                try:
                    print("自动化测试，仅使用临时身份和独立 Chromium", browser.version, flush=True)
                    exercise(app, Path(tmp), browser)
                finally:
                    browser.close()
    except Exception as error:
        # Neither the launch URL nor the private command output belongs in logs.
        site = [(f.name, f.lineno) for f in traceback.extract_tb(error.__traceback__) if f.filename == __file__]
        labels = ("项目已撤权、任务已暂停或结束", "成本比较证据不完整或已变化", "正在进行", "证据关联不一致", "需要一个新的目录", "未通过核对", "目录、工单或回执",
                  "缺少运行组件", "委托与独立身份不符", "任期不再有效", "请核对项目权限", "材料与工单",
                  "成员", "预算", "履历", "回执", "施工", "等待已到期", "试用版本", "独审请求", "操作未完成")
        reason = next((label for label in labels if label in str(error)), "")
        sys.exit(f"隔离测试失败 {type(error).__name__} {site} {reason}")
