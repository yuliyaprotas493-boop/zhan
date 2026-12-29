"""Chromium, one real cookie session, real event streams, no test hooks in product code."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import sys
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect
from browser_privacy import (GOAL, TITLE, SAVED, CONTROL, DRAFT, TERM, MARKERS,
                             open_tab, compose, recent, details, search, click, option, serve)

ADD = "沿花径向南走"
MORE = "绕过海棠园"
MARKERS.update(add="花径", more="海棠")


class Streams:
    """Count SSE responses of current documents. Chromium may omit requestfailed on reload."""
    def __init__(self, context):
        self.opened = 0
        self.live = {}
        context.on("response", self.response)
        for event in ("requestfinished", "requestfailed"):
            context.on(event, lambda req: self.live.pop(req, None))

    def response(self, response):
        req = response.request
        if req.is_navigation_request() and req.frame == req.frame.page.main_frame:
            self.live = {src: tab for src, tab in self.live.items() if tab != req.frame.page}
        if urlsplit(response.url).path == "/api/stage-e/events" and response.status == 200:
            assert response.headers["content-type"].startswith("text/event-stream")
            self.opened += 1
            self.live[response.request] = response.request.frame.page

    def measure(self, tabs):
        streams = [name for name, page in tabs.items() for source in self.live.values() if source == page]
        return dict(tabs=len(tabs), active=len(streams), pages=streams, opened=self.opened)


def lookup(page):
    page.get_by_label("菜单与对话").click()
    starts, replies = [], []
    route = "/api/stage-e/deliberations"
    page.on("request", lambda r: starts.append(True) if urlsplit(r.url).path == route else None)
    page.on("response", lambda r: replies.append(r.status) if urlsplit(r.url).path == route else None)
    field = page.get_by_role("searchbox")
    field.fill(TERM)
    results = page.locator(".drawer-results")
    try:
        expect(results).to_contain_text(TITLE, timeout=5500)
        matched = True
    except AssertionError:
        matched = False
    return dict(requests=len(starts), responses=replies.copy(), matched=matched,
                waiting="正在查找" in results.inner_text())


def continue_idea(page, added, previous):
    page.locator(".drawer-results").get_by_text(TITLE, exact=True).click()
    panel = page.locator(".discussion")
    for text in previous:
        expect(panel.get_by_text(text, exact=True).first).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/events") and r.request.method == "POST") as sent:
        option(page, added)
    assert sent.value.ok and sent.value.json()["options"] == [*previous, added]
    return sent.value.status


def sample(tabs, key):
    found = {}
    for label, page in tabs.items():
        body = page.locator("body").inner_text()
        fields = page.locator("input:visible,textarea:visible").evaluate_all("xs => xs.map(x => x.value).join(' ')")
        assert key not in body + fields
        marks = [kind for kind, word in MARKERS.items() if word in body or word in fields]
        if any(text in body for text in ("加入比较", "添加做法", "修改想法", "撤回讨论")):
            marks.append("edit")
        if marks:
            found[label] = marks
    return found


def exercise(context, url, key, work):
    streams = Streams(context)
    first = open_tab(context, url, key)
    with first.expect_response(lambda r: r.url.endswith("/goals") and r.request.method == "POST", timeout=30000) as sent:
        compose(first, GOAL, "开始办理")
    assert sent.value.ok and sent.value.json()["status"] == "awaiting_review"
    expect(first.get_by_text(GOAL, exact=True).first).to_be_visible()
    compose(first, CONTROL)
    expect(first.locator(".discussion")).to_contain_text(CONTROL)
    click(first, "返回")
    compose(first, TITLE)
    option(first, SAVED)
    assert streams.measure({"first": first})["active"] == 1
    tabs = {"first": first}
    for name in ("recent", "detail", "editing", "goal", "sixth"):
        page = tabs[name] = open_tab(context, url)
        if name in ("detail", "editing"):
            details(page)
        if name == "editing":
            click(page, "添加做法")
            page.get_by_placeholder("写一个值得比较的做法").fill(DRAFT)
        if name == "goal":
            page.locator("article[data-card-id]").filter(has_text=GOAL).dblclick()
            expect(page.get_by_role("dialog")).to_contain_text(GOAL)
    sixth = tabs["sixth"]
    sixth.wait_for_timeout(900)
    row = {"six": streams.measure(tabs), "sixSearch": lookup(sixth)}
    ok = row["sixSearch"]["matched"]
    if ok:
        row["sixAppend"] = continue_idea(sixth, ADD, [SAVED])
        for name in ("menu", "eighth", "ninth", "tenth"):
            page = tabs[name] = open_tab(context, url)
            expect(recent(page)).to_be_visible()
        page.wait_for_timeout(700)
        row.update(ten=streams.measure(tabs), tenSearch=lookup(page))
        assert row["tenSearch"]["matched"]
        row["tenAppend"] = continue_idea(page, MORE, [SAVED, ADD])
    # At saturation leave the old search pending. Closing one stream should free it.
    first.close()
    del tabs["first"]
    sixth.wait_for_timeout(1300)
    row["afterFirstClosed"] = streams.measure(tabs)
    if not ok:
        expect(sixth.locator(".drawer-results")).to_contain_text(TITLE, timeout=8000)
        row["appendAfterFirstClosed"] = continue_idea(sixth, ADD, [SAVED])
        tabs["menu"] = tabs.pop("recent")
    search(tabs["menu"])
    expect(tabs["detail"].locator(".discussion")).to_contain_text(ADD, timeout=8500)
    expect(tabs["editing"].get_by_placeholder("写一个值得比较的做法")).to_have_value(DRAFT)
    row["beforeRevocation"] = sample(tabs, key)
    before = row["beforeRevocation"]
    assert all("title" in before[name] for name in tabs) and "draft" in before["editing"]
    assert "edit" in before["editing"] and "query" in before["menu"]
    marker = work / "DELIBERATIONS_REVOKED"
    marker.touch(exist_ok=False)
    start = monotonic()
    for delay in (0.6, 3.5, 6.5):
        sixth.wait_for_timeout(max(0, int((delay - (monotonic()-start))*1000)))
        row[f"remainingAt{delay}"] = sample(tabs, key)
    row["goalOpen"] = tabs["goal"].get_by_role("dialog").get_by_text(GOAL, exact=True).is_visible()
    row["staleButton"] = tabs["editing"].get_by_role("button", name="加入比较").is_visible()
    marker.unlink()
    # Reopen from the same session. A refresh must not create another permanent stream.
    sixth.reload()
    details(sixth)
    for text in ([ADD, MORE] if ok else [ADD]):
        expect(sixth.locator(".discussion").get_by_text(text, exact=True).first).to_be_visible()
    assert DRAFT not in sixth.locator("body").inner_text()
    row["rereadAfterReload"] = True
    sixth.wait_for_timeout(1300)
    row["reconnected"] = streams.measure(tabs)
    if ok:
        # Reload the actual stream holder as well. Another page must take over.
        leader = tabs[row["reconnected"]["pages"][0]]
        leader.reload()
        expect(recent(leader)).to_be_visible()
        leader.wait_for_timeout(1300)
        row["afterLeaderReload"] = streams.measure(tabs)
        details(leader)
        expect(leader.locator(".discussion")).to_contain_text(MORE)
    points = ("six", "ten", "afterFirstClosed", "reconnected", "afterLeaderReload")
    row["passed"] = (ok and all(row[k]["active"] == 1 for k in points)
                     and all(row[k]["responses"] == [200] for k in ("sixSearch", "tenSearch"))
                     and row["afterLeaderReload"]["opened"] > row["reconnected"]["opened"]
                     and row["afterLeaderReload"]["pages"] != row["reconnected"]["pages"]
                     and row["afterFirstClosed"]["opened"] > row["ten"]["opened"]
                     and row["goalOpen"] and not row["staleButton"] and not row["remainingAt6.5"])
    return row


def run(kit, width):
    manifest = (kit / "manifest.json").read_bytes()
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copytree(kit, folder / "zhan-local")
        with sync_playwright() as p, serve(folder, sys.executable) as (url, key):
            browser = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
            context = browser.new_context(viewport={"width": width, "height": 844}, is_mobile=width < 800,
                                          has_touch=width < 800, timezone_id="Asia/Shanghai", service_workers="block")
            context.set_default_timeout(9000)
            blocked = []

            def local(route):
                addr = route.request.url
                if urlsplit(addr).netloc == urlsplit(url).netloc and key not in addr and "token=" not in addr:
                    return route.continue_()
                blocked.append(True)
                return route.abort()

            context.route("**/*", local)
            try:
                row = exercise(context, url, key, folder / "demo/work")
                assert not blocked
                return dict(revision=json.loads(manifest)["revision"], manifestSha256=sha256(manifest).hexdigest(),
                            chromium=browser.version, width=width, **row)
            finally:
                browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("width", type=int, choices=(390, 1366))
    args = parser.parse_args()
    result = run(args.kit.resolve(), args.width)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(not result["passed"])
