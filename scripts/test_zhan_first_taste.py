"""First visit on an extracted Linux kit. Never sign a review or accept a delivery."""
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from test_zhan_local_kit import connect, serve


HISTORY = json.loads((Path(__file__).resolve().parents[1] / "docs/batch3/round24-usage/observed.json").read_bytes())
EXPLORATION = HISTORY["discussion"]
WORDS = HISTORY["fileRequest"]["original"]


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def save(page, name, route):
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/"+route)) as sent:
        button(page, name).click()
    assert sent.value.ok, (name, sent.value.status)
    value = sent.value.json()
    if route != "goals":
        assert value["actionAllowed"] is False
    return value


def record(page, out, name):
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    page.screenshot(path=out/(name+".png"))


def start(page, text, *, only=False):
    button(page, "说说我的想法").click()
    page.locator(".input-sheet textarea").fill(text)
    note = save(page, "仅讨论" if only else "交给绽", "deliberations")
    expect(page.locator(".discussion").get_by_text(text, exact=True).first).to_be_visible()
    return note


def explore(page, out, log, posts):
    note = start(page, EXPLORATION["original"])
    assert note["history"][0]["requestedWork"] is True
    questions = [note["advice"]["question"]]
    card = page.get_by_role("article", name="先试一小段")
    expect(card).to_be_visible()
    for turn in EXPLORATION["rounds"][1:]:
        button(page, "回答这个问题").click()
        page.get_by_placeholder("说说你的想法，没想清楚也可以").fill(turn["advice"]["reply"]["text"])
        note = save(page, "保存回答", "events")
        questions.append(note["advice"]["question"])
        assert not note["options"] and not note["selected"] and note["advice"]["samples"][0] == "company"
        expect(card.get_by_text("看看有人相伴的日常片段")).to_be_visible()
    assert len(set(questions)) == 3, questions
    log["questions"] = questions
    log["constraints"] = note["advice"]["priorConstraints"]
    assert log["constraints"] == ["可我不想出门", "也不想和别人说话"]
    expect(page.get_by_text("之前也提过", exact=False)).to_be_visible()
    expect(button(page, "查看能办的事")).to_have_count(0)
    previous = len(posts)
    button(page, "继续读").click()
    expect(card.get_by_text("合作愉快", exact=False)).to_be_visible()
    card.scroll_into_view_if_needed()
    record(page, out, "read")
    original = card.locator("h3").inner_text()
    button(page, "换一种").click()
    expect(card.locator("h3")).not_to_have_text(original)
    expect(card.get_by_text("合作愉快", exact=False)).to_have_count(0)
    current = card.locator("h3").inner_text()
    button(page, "先停一下").click()
    expect(card).to_have_count(0)
    button(page, "再看刚才的例子").click()
    expect(card.locator("h3")).to_have_text(current)
    assert posts[previous:] == []
    log["sampleBrowsingPosts"] = len(posts[previous:])
    saved = save(page, "留下这个做法", "events")
    assert saved["options"] == [current] and not saved["selected"] and not saved["pins"]
    assert saved["revision"] == 4 and saved["history"][-1]["kind"] == "option"
    log["kept"] = current
    expect(card).to_have_count(0)
    expect(button(page, "考虑这个")).to_be_visible()
    record(page, out, "compare")


def no_order(page, out, log, posts, case):
    text = dict(unsure="我连遥控器怎么用都不知道，也不知道想不想看电视。",
                private=WORDS, count=WORDS.replace("三份", "四份"), extra=WORDS+"另外把文件发给客户。")[case]
    note = start(page, text, only=case == "private")
    assert not note["selected"] and not note["options"]
    if case == "unsure":
        expect(page.locator(".sample-page")).to_be_visible()
        record(page, out, "first")
        button(page, "回答这个问题").click()
        page.get_by_placeholder("说说你的想法，没想清楚也可以").fill("先到这里，不想继续了")
        note = save(page, "保存回答", "events")
        assert not note["advice"].get("samples")
        expect(page.locator(".sample-page")).to_have_count(0)
        expect(page.get_by_text("先停在这里。不需要解释原因。", exact=True)).to_be_visible()
    else:
        expect(page.locator(".sample-page")).to_have_count(0)
        if case == "private":
            assert not note["history"][0].get("requestedWork")
            assert "intent-preview" not in posts
        else:
            assert note["history"][0]["requestedWork"] is True
    log["revision"] = note["revision"]
    record(page, out, case)


def order(page, out, log, posts):
    button(page, "说说我的想法").click()
    page.locator(".input-sheet textarea").fill(WORDS)
    result = save(page, "交给绽", "goals")
    assert result["text"] == WORDS
    log["goal"] = result["id"]
    progress = page.locator(".order-progress")
    expect(progress).to_contain_text("演练未连接独审员", timeout=25000)
    assert "3 份材料已校验" in progress.inner_text()
    expect(button(page, "查看交付")).to_have_count(0)
    log["status"] = progress.inner_text()
    assert posts == ["intent-preview", "goals"], posts
    record(page, out, "order")
    button(page, "查看办理进度").click()
    people = page.get_by_role("region", name="本单分工")
    expect(people).to_be_visible()
    expect(people).to_contain_text("负责汇总，尚未提交")
    expect(people).to_contain_text("当前没有可签署的独审员")
    expect(people).to_contain_text("0/3 份")
    expect(people.locator(".order-members button")).to_have_count(3)
    log["responsibility"] = people.inner_text()
    people.scroll_into_view_if_needed()
    record(page, out, "roles")
    page.reload()
    expect(progress).to_contain_text("3 份材料已校验", timeout=17000)
    assert posts == ["intent-preview", "goals"]


def run(browser, kit, dest, width, case):
    out = dest / (case + str(width))
    out.mkdir()
    posts, errors, dialogs = [], [], []
    log = dict(chromium=browser.version, viewport=[width,844], case=case, posts=posts, dialogs=dialogs)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with ZipFile(kit) as archive:
            archive.extractall(folder)
        work = folder / "demo/work"
        with serve(folder, sys.executable) as (url, key):
            page, blocked = connect(browser, url, key, width)
            page.set_default_timeout(16000)
            page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
            page.on("pageerror", lambda err: errors.append(type(err).__name__))
            page.on("request", lambda r: posts.append(urlsplit(r.url).path.split("/")[-1]) if r.method == "POST" else None)
            try:
                if case == "explore":
                    explore(page, out, log, posts)
                elif case == "order":
                    order(page, out, log, posts)
                else:
                    no_order(page, out, log, posts, case)
                assert not blocked and not errors and not dialogs, (len(blocked), errors, dialogs)
            except Exception:
                page.screenshot(path=out/"failure.png")
                raise
            finally:
                page.close()
        receipts = list(work.glob("private/units/*/runtime/receipts/*.json"))
        goals = list(work.glob("goals/g-*/meta.json"))
        assert not list(work.glob("goals/g-*/acceptance.json"))
        if case == "order":
            assert len(goals) == 1 and len(receipts) == 3
            meta = json.loads(goals[0].read_bytes())
            assert meta["text"] == WORDS and not meta["modelCalls"] and meta["status"] == "awaiting_review"
            assert all(json.loads(p.read_bytes())["status"] == "succeeded" for p in receipts)
        else:
            assert not receipts and not goals and "goals" not in posts
        log.update(goals=len(goals), receipts=len(receipts), ownerAcceptance=False, pageErrors=errors,
                   externalRequests=len(blocked), archiveSha256=sha256(kit.read_bytes()).hexdigest())
        (out/"result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2)+"\n")
        print(out.name, len(goals), "goals", len(receipts), "receipts", posts, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kit", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--widths", type=int, nargs="+", default=[390,1366,320])
    parser.add_argument("--cases", nargs="+", default=["explore","unsure","order","private","count","extra"])
    args = parser.parse_args()
    args.output.mkdir()
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True, args=["--disable-dev-shm-usage"])
        for width in args.widths:
            for case in args.cases:
                run(chromium, args.kit, args.output, width, case)
        chromium.close()
