"""Use only two local trial kits, their default examples and a new disposable data directory."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import OLD, NEW

WISH = "给小区读书会选一个方便的时间"
CHOICES = ["周三晚上", "周六上午"]
SOURCE = "演练场地表"
EVIDENCE = "周六阅览室有空位。"
REASON = "周末不用赶下班高峰。"
OBSERVED = "第一次有四人准时参加。"
ADDED = "第二次有五人到场。"
OBJECTIVE = "生成项目文件校验清单"


def snapshot(root):
    assert not any(p.is_symlink() for p in root.rglob("*"))
    return {p.relative_to(root): sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()}


def clean_env(tmp):
    return dict(PATH="/usr/bin:/bin", HOME=str(tmp), TMPDIR=str(tmp), LANG="C.UTF-8")


def command(kit, data):
    return [sys.executable, "-IBS", kit / "start.py", "--port", "0", "--data", data]


@contextmanager
def trial(browser, kit, data):
    child = subprocess.Popen(command(kit, data), cwd=kit, env=clean_env(data.parent),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert select.select([child.stdout], [], [], 16)[0]
        line = child.stdout.readline()
        if not line:
            raise RuntimeError("本地试用包启动失败", child.stderr.read()[-350:])
        url = line.split()[0]
        assert urlsplit(url).hostname == "127.0.0.1"
        token = json.loads((data / "work/.owner").read_bytes())
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                timezone_id="Asia/Shanghai")
        page.set_default_timeout(7000)
        blocked = []

        def guard(route):
            target = urlsplit(route.request.url)
            if target.scheme == "http" and target.netloc == urlsplit(url).netloc and token not in route.request.url:
                return route.continue_()
            blocked.append("external")
            route.abort()

        page.route("**/*", guard)
        page.on("pageerror", lambda _: blocked.append("error"))
        page.goto(url)
        click(page, "菜单与对话")
        page.get_by_placeholder("输入连接密钥").fill(token)
        click(page, "连接")
        expect(page.get_by_text("任务", exact=True)).to_be_visible()
        writes = []
        page.on("request", lambda r: writes.append(r.method) if r.method != "GET" else None)
        try:
            yield page, writes
        finally:
            page.close()
        assert not blocked
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
        child.communicate(timeout=8)


def click(page, label):
    page.get_by_role("button", name=label, exact=True).click()


def get(page, path, code=200):
    status, body = page.evaluate("""async path=>{
        const response=await fetch('/api/stage-e/'+path);
        return [response.status, await response.json()];
    }""", path)
    assert status == code, (path.split("/")[0], status)
    return body


def submit(page, label, endpoint="/events"):
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(endpoint)) as saved:
        click(page, label)
    assert saved.value.ok
    return saved.value.json()


def outcome(page, content):
    click(page, "记录实际结果")
    page.get_by_label("与预期相比").select_option("confirmed")
    page.get_by_label("实际发生了什么？").fill(content)
    return submit(page, "保存结果")


def create(page):
    click(page, "记一件事")
    page.get_by_role("textbox").fill(WISH)
    submit(page, "仅讨论", "/deliberations")
    for choice in CHOICES:
        click(page, "添加做法")
        page.get_by_label("写一个值得比较的做法").fill(choice)
        submit(page, "加入比较")
    card = page.locator(".wish-candidate").filter(has_text=CHOICES[1])
    click(card, "补材料")
    page.get_by_label("材料出处").fill(SOURCE)
    page.get_by_label("这份材料具体说明了什么？").fill(EVIDENCE)
    submit(page, "保存材料")
    click(card, "考虑这个")
    page.get_by_label("为什么这样选？（可留空）").fill(REASON)
    submit(page, "记下这次选择")
    note = outcome(page, OBSERVED)
    click(page, "返回")
    order(page)
    return note


def order(page):
    click(page, "记一件事")
    page.get_by_role("textbox").fill(OBJECTIVE)
    goal = submit(page, "开始办理", "/goals")
    assert goal["status"] in {"needs_reconcile", "awaiting_review"}
    return goal


def inspect(page, expected, count):
    note = get(page, "deliberations/" + expected["id"])
    for key in ("id", "history", "text", "original", "selected", "reason", "options", "evidence", "outcomes",
                "revision", "updatedAt", "needsReview", "status"):
        assert note[key] == expected[key], key
    assert not note["actionAllowed"] and note["original"] == note["text"] == WISH
    assert (note["options"], note["selected"], note["reason"]) == (CHOICES, CHOICES[1], REASON)
    entry, = note["evidence"]
    assert (entry["option"], entry["text"], entry["source"], entry["position"]) == (CHOICES[1], EVIDENCE, SOURCE, "support")
    assert [o["text"] for o in note["outcomes"]] == [OBSERVED, ADDED][:count]
    assert all(o["impact"] == "confirmed" and o["verified"] is False for o in note["outcomes"])
    listing = get(page, "workspaces")
    task, = listing["workspaces"]
    detail = get(page, "workspaces/" + task["id"])
    delivery = detail["projectDelivery"]
    assert detail["status"] in {"needs_reconcile", "awaiting_review"}
    unknown = len(detail["unknownUnits"])
    if unknown:
        assert detail["status"] == "needs_reconcile" and "未知" in detail["costLabel"]
    else:
        assert detail["status"] == "awaiting_review"
    print("讨论", note["revision"], "历史", [row["kind"] for row in note["history"]])
    print("任务", detail["status"], "待核", unknown, "回执读数", detail["runtime"]["receiptCount"],
          "费用", detail["costLabel"], "签收", delivery["accepted"])
    assert delivery["trialNoSigner"] and delivery["rehearsal"] and not delivery["accepted"] and not delivery["verified"]
    assert listing["trialNoSigner"] and listing["deliberations"] and not listing.get("development")
    assert listing["approvedObjective"] == OBJECTIVE and OBJECTIVE not in listing["remainingObjectives"]
    members = get(page, "members")
    assert sum(m["receipts"] for m in members["operators"]) == 3 - len(detail["unknownUnits"])
    return ({k: v for k, v in listing.items() if k not in ("workspaces", "session")}, task["id"], members, detail["status"], detail["unknownUnits"])


def reopen(page):
    click(page, "打开快捷轮盘")
    click(page, "裁决")
    page.get_by_role("button", name=WISH, exact=True).dblclick()
    expect(page.get_by_role("heading", name=WISH, exact=True)).to_be_visible()
    expect(page.get_by_text(REASON, exact=False).first).to_be_visible()


def pinned(data):
    work = data / "work"
    task, = work.glob("goals/*/meta.json")
    meta = json.loads(task.read_bytes())
    assert meta["text"] == OBJECTIVE and meta["status"] in {"needs_reconcile", "awaiting_review"} and not meta["modelCalls"]
    assert not list(work.glob("goals/*/acceptance.json"))
    paths = [data / "trial-reviewer.json", work / ".owner", work / "authority.json",
             work / "order.json", data / "organization/organization.json"]
    authority = json.loads((work / "authority.json").read_bytes())
    assert set(authority) == {"manageSeats", "deliberations", "reviewer", "rehearsal"}
    assert authority["manageSeats"] == authority["deliberations"] and authority["rehearsal"]
    receipts = list(work.glob("private/units/*/runtime/receipts/*.json"))
    reviews = list(work.glob("private/review-requests/*.json"))
    assert len(receipts) == len(reviews) == sum(s["status"] == "succeeded" for s in meta["receipts"].values())
    assert all(json.loads(r.read_bytes())["status"] == "succeeded" for r in receipts)
    paths.extend([task, data / "organization/roster-v1.json", work / "records" / json.loads((work / "order.json").read_bytes())])
    paths.extend(p for p in (data / "samples").rglob("*") if p.is_file())
    return {p.relative_to(data): p.read_bytes() for p in paths + receipts + reviews}


def run(browser, kits, root):
    for rev in (OLD, NEW):
        with ZipFile(kits / (rev[:7] + ".zip")) as z:
            assert json.loads(z.read("zhan-local/manifest.json"))["revision"] == rev
            z.extractall(root / rev)
    old, new = [root / rev / "zhan-local" for rev in (OLD, NEW)]
    data, backup = root / "trial", root / "backup"
    print("Chromium", browser.version, "旧版建档", OLD[:7])
    print("试用原话", WISH, "比较", CHOICES, "出处", SOURCE, "依据", EVIDENCE)
    print("选择", CHOICES[1], "理由", REASON, "初次反馈", OBSERVED)
    print("未决任务", OBJECTIVE, "启动前 /proc 数字目录数", sum(p.name.isdecimal() for p in Path("/proc").iterdir()))
    with trial(browser, old, data) as (page, writes):
        prior = create(page)
        baseline = inspect(page, prior, 1)
        assert prior["revision"] == 6 and writes == ["POST"] * 7
        print("原授权", baseline[0], "成员", len(baseline[2]["operators"]) + len(baseline[2]["bots"]))
    protected = pinned(data)
    print("实际运行回执文件", sum("receipts" in p.parts for p in protected))
    original = snapshot(data)
    shutil.copytree(data, backup)
    assert original == snapshot(backup)
    print("停机备份", len(original), "个文件，逐文件核对一致。")
    check = subprocess.run([*command(new, data), "--check", "--compare-costs"], cwd=new,
                           env=clean_env(root), capture_output=True, text=True, timeout=10)
    assert check.returncode and "已有演练不能增加成本比较" in check.stderr and snapshot(data) == original
    print("新版拒绝给旧工作区增加成本比较，预检未改数据。")
    print("原路径换用", NEW[:7])
    with trial(browser, new, data) as (page, writes):
        assert inspect(page, prior, 1) == baseline
        reopen(page)
        after = outcome(page, ADDED)
        assert after["history"][:-1] == prior["history"] and after["revision"] == prior["revision"] + 1
        assert inspect(page, after, 2) == baseline
        assert writes == ["POST"]
        print("升级追加", ADDED, "新增写请求", len(writes))
    assert pinned(data) == protected
    with trial(browser, new, data) as (page, writes):
        assert inspect(page, after, 2) == baseline and not writes
    assert pinned(data) == protected
    print("新版冷重开仍保留新增反馈，原任务元数据、用户、权限、组织、材料及回执文件集合均一致。")
    data.rename(root / "preserved")
    shutil.copytree(backup, data)
    assert snapshot(data) == original
    with trial(browser, old, data) as (page, writes):
        assert inspect(page, prior, 1) == baseline and not writes
        reopen(page)
    assert pinned(data) == protected
    print("原路径恢复旧版冷备份，旧版读取原始记录。")
    data.rename(root / "old-recovered")
    shutil.copytree(backup, data)
    assert snapshot(data) == original
    with trial(browser, new, data) as (page, writes):
        assert inspect(page, prior, 1) == baseline and not writes
    assert pinned(data) == protected
    print("再次原路径恢复同一备份，新版直接读取原始记录。")
    # Separate disposable copy: a stopped old grant must not grant access on reopening.
    data.rename(root / "new-recovered")
    shutil.copytree(backup, data)
    marker = data / "work/DELIBERATIONS_REVOKED"
    marker.touch(exist_ok=False)
    for kit in (old, new):
        with trial(browser, kit, data) as (page, writes):
            assert get(page, "workspaces")["deliberations"] is False
            denied = get(page, "deliberations/" + prior["id"], code=403)
            assert set(denied) == {"error"} and not writes
        assert marker.exists() and pinned(data) == protected
    print("独立撤权副本，两个版本均关闭讨论并拒绝读取原内容（403）。")
    assert snapshot(backup) == original

    # A separate E20 directory never submitted a task. New dispatch here cannot
    # replay, resume, or implicitly authorize any part of the pending task above.
    other = root / "fresh"
    with trial(browser, old, other) as (page, writes):
        before = get(page, "workspaces")
        assert not before["workspaces"] and not writes
    with trial(browser, new, other) as (page, writes):
        assert not get(page, "workspaces")["workspaces"]
        fresh = order(page)
        assert fresh["status"] == "awaiting_review" and fresh["runtime"]["receiptCount"] == 3
        assert not fresh["projectDelivery"]["accepted"] and writes == ["POST"]
    state = pinned(other)
    with trial(browser, new, other) as (page, writes):
        detail = get(page, "workspaces/" + fresh["id"])
        assert detail["status"] == "awaiting_review" and not writes
        assert detail["runtime"]["receiptCount"] == 3 and not detail["projectDelivery"]["accepted"]
    assert pinned(other) == state
    print("独立的旧版空目录升级后只新建一单，3 份真实执行回执，重开仍为 awaiting_review，未签收。")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    os.umask(0o077)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            run(browser, Path(sys.argv[1]).resolve(), Path(tmp))
        finally:
            browser.close()
