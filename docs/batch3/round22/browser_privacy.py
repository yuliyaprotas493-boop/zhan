"""Same-session browser regression on disposable copies of an extracted zhan-local package."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "round22-audit"))
from find import click, connect, option, serve

TITLE = "周末去南湾观鸟，怎么安排路线？"
SAVED = "从石桥出发"
DRAFT = "改从柳堤折返"
CONTROL = "把自然笔记装订成册"
TERM = "观鸟"
GOAL = "生成项目文件校验清单"
MARKERS = dict(title="南湾", saved="石桥", draft="柳堤", control="自然笔记", query=TERM)


def open_tab(context, url, key=None):
    page = context.new_page()
    page.goto(url)
    if key:
        page.get_by_label("菜单与对话").click()
        page.get_by_placeholder("输入连接密钥").fill(key)
        click(page, "连接")
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    return page


def compose(page, text, action="仅讨论"):
    page.get_by_label("记一件事").click()
    page.locator(".input-sheet textarea").fill(text)
    click(page, action)


def recent(page):
    return page.locator("button.wish-row").filter(has_text=TITLE)


def details(page):
    recent(page).press("Enter")
    expect(page.locator(".discussion").get_by_text(SAVED, exact=True).first).to_be_visible()


def search(page):
    page.get_by_label("菜单与对话").click()
    box = page.get_by_role("searchbox")
    box.fill(TERM)
    expect(page.locator(".drawer-results")).to_contain_text(TITLE)
    return box


def setup(context, url, key, width, blocked):
    owner = open_tab(context, url, key)
    with owner.expect_response(lambda r: r.url.endswith("/goals") and r.request.method == "POST", timeout=30000) as sent:
        compose(owner, GOAL, "开始办理")
    assert sent.value.ok and sent.value.json()["status"] == "awaiting_review"
    expect(owner.get_by_text(GOAL, exact=True).first).to_be_visible()
    compose(owner, CONTROL)
    expect(owner.locator(".discussion").get_by_text(CONTROL, exact=True).first).to_be_visible()
    click(owner, "返回")
    compose(owner, TITLE)
    option(owner, SAVED)
    tabs = {"owner": owner}
    # Keep five tabs on one session cookie. A sixth persistent HTTP/1.1 SSE
    # connection would starve the same origin of ordinary request slots.
    for label in ("recent", "detail", "editing", "menu"):
        page = tabs[label] = open_tab(context, url)
        expect(recent(page)).to_be_visible()
        if label in ("detail", "editing"):
            details(page)
        if label == "editing":
            click(page, "添加做法")
            page.get_by_placeholder("写一个值得比较的做法").fill(DRAFT)
        if label == "menu":
            search(page)
    goal, extra = connect(context.browser, url, key, width)
    blocked.append(extra)
    goal.locator("article[data-card-id]").filter(has_text=GOAL).dblclick()
    expect(goal.get_by_role("dialog").get_by_text(GOAL, exact=True)).to_be_visible()
    tabs["goal"] = goal
    return tabs


# Include form values (innerText omits drafts), open overlays and the underlying page.
# Return flags only, never page text, control values, server addresses or credentials.
def observe(tabs, key):
    report = {}
    for label, page in tabs.items():
        body = page.locator("body").inner_text()
        fields = page.locator("input:visible,textarea:visible").evaluate_all("xs => xs.map(x => x.value).join(' ')")
        assert key not in body + fields
        marks = [k for k, v in MARKERS.items() if v in body or v in fields]
        row = report[label] = dict(markers=marks)
        if label == "menu":
            row["matches"] = TITLE in page.get_by_label("工具抽屉").inner_text()
        if label in ("owner", "detail", "editing"):
            row["readOnly"] = "已撤回" in body
            row["editing"] = any(s in body for s in ("加入比较", "添加做法", "修改想法", "确认撤回讨论"))
        if label == "goal":
            row["stillOpen"] = GOAL in body and page.get_by_role("dialog").is_visible()
    return report


def exercise(context, url, key, work, action, width, blocked):
    tabs = setup(context, url, key, width, blocked)
    actor, editor, menu = tabs["owner"], tabs["editing"], tabs["menu"]
    statuses = []
    editor.on("response", lambda r: statuses.append(r.status)
              if r.url.endswith("/events") and r.request.method == "POST" else None)
    result = {"action": action, "before": observe(tabs, key)}
    start = result["before"]
    assert start["menu"]["matches"] and start["goal"]["stillOpen"] and "draft" in start["editing"]["markers"]
    marker = work / "DELIBERATIONS_REVOKED"
    withdraw = action == "withdraw"
    if withdraw:
        click(actor, "撤回讨论")
        with actor.expect_response(lambda r: r.url.endswith("/events") and r.request.method == "POST") as changed:
            click(actor, "确认撤回讨论")
        assert changed.value.ok and changed.value.json()["status"] == "withdrawn"
    else:
        marker.touch(exist_ok=False)
    begin = monotonic()
    for offset in (0.6, 3.5, 6.5):
        sleep(max(0, offset - (monotonic() - begin)))
        result[f"at{offset}"] = observe(tabs, key)
    last = result["at6.5"]
    button = editor.get_by_role("button", name="加入比较", exact=True)
    submitted = button.is_visible() and button.is_enabled()
    if submitted:
        button.click()
        editor.wait_for_timeout(700)
    result["oldForm"] = dict(clicked=submitted, responses=statuses, after=observe({"editing": editor}, key)["editing"])
    searchbox = menu.get_by_role("searchbox")
    if searchbox.is_visible() and searchbox.is_enabled():
        searchbox.fill("")
        searchbox.fill(TERM)
        menu.wait_for_timeout(600)
    result["newSearchMatches"] = TITLE in menu.get_by_label("工具抽屉").inner_text()
    failures = []
    if last["menu"]["matches"] or result["newSearchMatches"]:
        failures.append("search")
    if not last["goal"]["stillOpen"]:
        failures.append("unrelated goal closed")
    if withdraw:
        if "title" in last["recent"]["markers"] or "control" not in last["recent"]["markers"]:
            failures.append("recent ideas")
        for label in ("owner", "detail", "editing"):
            if not last[label]["readOnly"] or last[label]["editing"]:
                failures.append(label + " not read-only")
    else:
        for label, row in last.items():
            if row["markers"] or row.get("editing"):
                failures.append(label + " retained private fields")
        marker.unlink()
    if submitted or any(code < 400 for code in statuses):
        failures.append("stale submit control")
    # Read independently after grant restoration, or explicitly choose the withdrawal history.
    actor.reload()
    expect(actor.locator("button.wish-row").filter(has_text=CONTROL)).to_be_visible()
    if withdraw:
        click(actor, "查看全部想法")
        group = actor.locator("section.mv9-task-section").filter(has_text="已撤回")
        expect(group.get_by_text(TITLE, exact=True)).to_be_visible()
        group.get_by_role("button", name=TITLE, exact=True).press("Enter")
        expect(actor.locator(".discussion")).to_contain_text("已撤回")
        result["historyReadOnly"] = not actor.get_by_role("button", name="修改想法").is_visible()
        if not result["historyReadOnly"]:
            failures.append("withdrawn history editable")
    else:
        details(actor)
        result["restoredAfterReload"] = actor.get_by_role("button", name="修改想法").is_visible()
        if not result["restoredAfterReload"]:
            failures.append("restoration")
    assert DRAFT not in actor.locator("body").inner_text()
    result["failed"] = failures
    return result


def run(kit, width, action):
    manifest = (kit / "manifest.json").read_bytes()
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copytree(kit, folder / "zhan-local")
        with sync_playwright() as p, serve(folder, sys.executable) as (url, key):
            browser = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
            context = browser.new_context(viewport={"width": width, "height": 844}, is_mobile=width < 800,
                                          has_touch=width < 800, timezone_id="Asia/Shanghai", service_workers="block")
            context.set_default_timeout(8500)
            blocked = []

            def local(route):
                addr = route.request.url
                if urlsplit(addr).netloc == urlsplit(url).netloc and key not in addr and "token=" not in addr:
                    return route.continue_()
                blocked.append(True)
                return route.abort()

            context.route("**/*", local)
            try:
                row = exercise(context, url, key, folder / "demo/work", action, width, blocked)
                assert not any(blocked)
                return dict(revision=json.loads(manifest)["revision"], manifestSha256=sha256(manifest).hexdigest(),
                            chromium=browser.version, width=width, **row)
            finally:
                browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    os.umask(0o077)
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("kit", type=Path)
    args.add_argument("width", type=int, choices=(390, 1366))
    args.add_argument("action", choices=("withdraw", "revoke"))
    opts = args.parse_args()
    row = run(opts.kit.resolve(), opts.width, opts.action)
    print(json.dumps(row, ensure_ascii=False, indent=2))
    raise SystemExit(bool(row["failed"]))
