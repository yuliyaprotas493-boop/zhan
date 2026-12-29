"""Exercise consent, lost acknowledgements and restart on an extracted local V9 kit."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from test_zhan_first_taste import WORDS, start, record, button
from test_zhan_local_kit import connect, serve


REPORT = "查找内容相同的文件"
INITIAL = WORDS.replace("别删", "删掉重复的")
SHORT = "帮我找出并删除重复文件"
CHOICE = "只查重，不删除"
PROGRESS = "查看查重进度"


def check_files(work, out, log):
    meta, = work.glob("goals/g-*/meta.json")
    props = json.loads(meta.read_bytes())
    assert props["status"] == "awaiting_review" and props["text"] == REPORT and not props["modelCalls"]
    receipts = sorted(work.glob("private/units/*/runtime/receipts/*.json"))
    assert len(receipts) == 3 and all(json.loads(p.read_bytes())["status"]=="succeeded" for p in receipts)
    assert not list(work.glob("goals/g-*/acceptance.json"))
    assert not list(work.glob("private/review-requests/*.sig"))
    assert all("删除".encode() not in p.read_bytes() and "删掉".encode() not in p.read_bytes()
               for p in meta.parent.rglob("*") if p.is_file())
    log.update(goal=meta.parent.name, objective=props["text"], receipts=len(receipts),
               status=props["status"], modelCalls=0, ownerAcceptance=False)
    return {str(p.relative_to(work)): sha256(p.read_bytes()).hexdigest() for p in receipts}


def run(browser, kit, dest, width, case):
    out = dest / (case + str(width))
    out.mkdir()
    posts, errors, dialogs, drops = [], [], [], []
    log = dict(chromium=browser.version, width=width, case=case, archiveSha256=sha256(kit.read_bytes()).hexdigest(),
               posts=posts, dialogs=dialogs, errors=errors)
    text = SHORT if case == "short" else INITIAL
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with ZipFile(kit) as archive:
            archive.extractall(folder)
        work = folder/"demo/work"
        for reopen in (False, True):
            with serve(folder, sys.executable) as (url, key):
                page, blocked = connect(browser, url, key, width)
                page.set_default_timeout(15000)
                page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
                page.on("pageerror", lambda err: errors.append(type(err).__name__))
                page.on("request", lambda r: posts.append(urlsplit(r.url).path.rsplit("/",1)[1])
                        if r.method == "POST" else None)
                try:
                    if reopen:
                        button(page, "菜单与对话").click()
                        page.get_by_role("searchbox", name="搜索工作台").fill(text)
                        result = page.get_by_role("group", name="搜索结果").get_by_role("button")
                        expect(result).to_have_count(1)
                        result.click()
                        expect(button(page, PROGRESS)).to_be_enabled()
                        expect(button(page, CHOICE)).to_have_count(0)
                        record(page, out, "reopen")
                        button(page, PROGRESS).click()
                    else:
                        note = start(page, text)
                        offer = note["localOrder"]
                        assert offer["objective"] == REPORT and offer["files"] == 3 and "goalId" not in offer
                        expect(button(page, CHOICE)).to_be_visible()
                        expect(button(page, "回答这个问题")).to_have_count(0)
                        expect(button(page, "继续讨论其他做法")).to_be_enabled()
                        assert not list(work.glob("goals/g-*"))
                        assert posts == ["intent-preview", "deliberations"], posts
                        record(page, out, "choice")
                        if case == "lost":
                            def lose_reply(route):
                                req = route.request
                                assert req.method=="POST" and urlsplit(req.url).netloc == urlsplit(url).netloc
                                ack = route.fetch(max_retries=0, max_redirects=0)
                                assert ack.ok and ack.json()["text"] == REPORT
                                drops.append(ack.json()["id"])
                                route.abort()
                            page.route("**/deliberations/*/orders", lose_reply)
                        with page.expect_request(lambda r:r.method=="POST" and r.url.endswith("/orders")) as order:
                            if case == "double":
                                button(page, CHOICE).dblclick()
                            else:
                                button(page, CHOICE).click()
                        assert order.value.post_data_json == dict(revision=1, objective=REPORT, confirmation=offer["confirmation"])
                        # A verified link is sufficient even if the reply was lost.
                        # No further button click before the task becomes visible.
                    people = page.get_by_role("region", name="本单分工")
                    expect(people).to_be_visible(timeout=15000)
                    expect(people).to_contain_text("当前没有可签署的独审员", timeout=15000)
                    expect(people).to_contain_text("0/3 份")
                    expect(button(page, "查看交付")).to_have_count(0)
                    people.scroll_into_view_if_needed()
                    record(page, out, "after" if reopen else "task")
                    assert not blocked and not errors and not dialogs
                    assert posts == ["intent-preview", "deliberations", "orders"], posts
                except Exception:
                    page.screenshot(path=out/"failure.png")
                    raise
                finally:
                    page.close()
            checked = check_files(work, out, log)
            if reopen:
                assert previous == checked
            else:
                previous = checked
        assert drops == ([log["goal"]] if case=="lost" else [])
        log.update(droppedReplies=len(drops), unchangedReceipts=checked, externalRequests=0)
        (out/"result.json").write_text(json.dumps(log,ensure_ascii=False,indent=2)+"\n")
        print(out.name, log["goal"], posts, len(drops), "lost", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("kit", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--widths", type=int, nargs="+", default=[390,1366,320])
    parser.add_argument("--cases", nargs="+", choices=["double","lost","short"], default=["double","lost","short"])
    args = parser.parse_args()
    args.output.mkdir()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            for width in args.widths:
                for case in args.cases:
                    run(browser, args.kit, args.output, width, case)
        finally:
            browser.close()
