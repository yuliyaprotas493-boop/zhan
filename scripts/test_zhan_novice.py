"""Offline first visit and cold restarts. Supply a trusted release ZIP or clean zhan-local directory."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import connect, serve

FIRST = "我把周末去河畔读书的安排记在这里，下次怎么找回这份读书计划？"
OPTIONS = ["翻最近的想法", "在菜单里搜几个字"]
WHY = "记得地点，不一定记得写下来的日期。"
RESULT = "我在菜单里搜了“河畔”，打开原讨论，两种做法和上次选择都还在。"
TRIGGER = "读书计划"
RELATED = "周末看书的安排记在哪里了？"
NEXT = "下周换一本书，之前的读书计划怎么接着用？"


def visit(browser, url, owner, width, step, output, report):
    try:
        page, blocked = connect(browser, url, owner, width)
    except Exception:
        raise RuntimeError("Trial connection failed") from None
    assert any(c["name"] == "stage_e_session" and c["httpOnly"] for c in page.context.cookies())
    report["connections"] += 1
    # Count actual button/summary clicks after connection. Text entry, scrolling and
    # select_option are separate actions. Do not install handlers in application state.
    clicks = page.evaluate_handle("""() => {
        const seen = [];
        document.addEventListener("click", e => {
            const el = e.target.closest("button,summary");
            if (e.isTrusted && el) seen.push(el.ariaLabel || el.innerText.trim());
        }, {capture:true, passive:true});
        return seen;
    }""")
    errors, posts = [], []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("dialog", lambda d: (errors.append(d.type), d.dismiss()))
    page.on("request", lambda r: posts.append(urlsplit(r.url).path.split("/")[-1]) if r.method == "POST" else None)
    panel = page.locator(".discussion")
    recall = panel.locator(".wish-recalled")
    editor = panel.locator(".wish-editor")

    def shot(name):
        assert owner not in page.locator("body").inner_text() and not errors and not blocked
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.locator(".sheet-body:visible,.discussion:visible,.input-sheet:visible").evaluate_all(
            "els => els.every(el => el.scrollWidth <= el.clientWidth + 1)")
        page.screenshot(path=output / (name + ".png"), animations="disabled")

    def activate(target):
        if width < 800:
            target.tap()
        else:
            target.click()

    def click(name):
        activate(page.get_by_role("button", name=name, exact=True))

    def save(name, operation="events"):
        with page.expect_response(lambda r: r.url.endswith("/" + operation) and r.request.method == "POST") as got:
            click(name)
        assert got.value.status == 200
        row = got.value.json()
        assert row["actionAllowed"] is False
        expect(editor).to_have_count(0)
        return row

    def create(text):
        activate(page.get_by_label("记一件事"))
        page.locator(".wish-form textarea").fill(text)
        row = save("仅讨论", "deliberations")
        assert row["original"] == text and row["options"] == [] and row["selected"] is None
        expect(panel.get_by_text(text, exact=True).first).to_be_visible()
        expect(panel).to_contain_text("仅在本项目讨论，未开始执行。")
        return row

    def add(text):
        click("添加做法")
        editor.locator("textarea").fill(text)
        return save("加入比较")

    def find():
        activate(page.get_by_label("菜单与对话"))
        page.get_by_role("searchbox").fill("河畔")
        activate(page.locator(".drawer-results").get_by_text(FIRST, exact=True))
        expect(panel.get_by_role("heading", name=FIRST, exact=True)).to_be_visible()
        for text in OPTIONS:
            expect(panel.locator(".wish-candidate").filter(has_text=text)).to_be_visible()
        heading = "这次的选择" if step == 1 else "上次的选择"
        choice = panel.locator("article").filter(has=page.get_by_role("heading", name=heading, exact=True))
        expect(choice.get_by_text(OPTIONS[1], exact=True)).to_be_visible()
        expect(choice.get_by_text(WHY)).to_be_visible()

    def remember():
        click("下次提醒我")
        field = editor.get_by_label("下次提到什么时提醒你？")
        if step == 1:
            report["triggerDefaultedToChoice"] = field.input_value() == OPTIONS[1]
            shot("03-default")
        field.fill(TRIGGER)
        row = save("保存提醒")
        assert row["pins"] == [{"outcomeRevision": row["outcomes"][0]["revision"], "trigger": TRIGGER}]
        expect(panel).to_contain_text(f"提到「{TRIGGER}」时提醒")

    def absent(text):
        row = create(text)
        assert row["reminderMatches"] == [] and RESULT not in str(row)
        expect(recall).to_have_count(0)
        expect(panel).not_to_contain_text(RESULT)

    if step == 1:
        expect(page.locator(".wish-welcome")).to_be_visible()
        shot("01-first")
        assert not create(FIRST)["reminderMatches"]
        for i, name in enumerate(OPTIONS):
            assert add(name)["options"] == OPTIONS[:i+1]
        second = panel.locator(".wish-candidate").filter(has_text=OPTIONS[1])
        activate(second.get_by_role("button", name="考虑这个"))
        editor.locator("textarea").fill(WHY)
        assert save("记下这次选择")["selected"] == OPTIONS[1]
        click("返回")
        find()
        shot("02-found")
        click("记录实际结果")
        editor.get_by_label("与预期相比").select_option("confirmed")
        editor.locator("textarea").fill(RESULT)
        recorded, = save("保存结果")["outcomes"]
        assert recorded["text"] == RESULT and recorded["option"] == OPTIONS[1] and recorded["verified"] is False
        remember()
        shot("04-saved")
    elif step == 2:
        expect(page.locator(".wish-row").filter(has_text=FIRST)).to_be_visible()
        row = create(RELATED)
        report["recallWithoutTrigger"] = bool(row["reminderMatches"])
        expect(recall).to_have_count(int(report["recallWithoutTrigger"]))
        shot("05-related")
        click("返回")
        item = create(NEXT)
        assert WHY not in str(item)
        match, = item["reminderMatches"]
        assert match["text"] == RESULT and match["trigger"] == TRIGGER and match["verified"] is False
        expect(recall).to_contain_text(RESULT)
        shot("06-reminder")
        click("回看原讨论")
        expect(panel).to_contain_text(FIRST)
        more = "从提醒里打开原讨论"
        updated = add(more)
        assert updated["id"] == match["topicId"] and updated["options"] == [*OPTIONS, more]
        assert updated["selected"] == OPTIONS[1] and updated["outcomes"][0]["text"] == RESULT
        added = panel.locator(".wish-candidate").filter(has_text=more)
        expect(added).to_be_visible()
        added.scroll_into_view_if_needed()
        report["continuedInOriginal"] = True
        shot("07-continued")
        stop = panel.get_by_role("button", name="停用提醒")
        stop.scroll_into_view_if_needed()
        shot("08-on")
        off = save("停用提醒")
        assert not off["pins"] and off["outcomes"] == updated["outcomes"]
        expect(panel.locator(".wish-pins")).to_contain_text(RESULT)
        expect(panel.locator(".wish-pins")).to_contain_text("下次提醒我")
        expect(stop).to_have_count(0)
        shot("09-off")
        click("回到刚才的想法")
        expect(panel).to_contain_text(NEXT)
        expect(recall).to_have_count(0)
        click("返回")
        absent("读书计划改到上午，还能翻到吗？")
        report["stopped"] = True
    elif step == 3:
        expect(page.locator(".wish-row").filter(has_text=NEXT)).to_be_visible()
        find()
        expect(panel.locator(".wish-pins")).to_contain_text(RESULT)
        expect(panel.locator(".wish-pins")).to_contain_text("下次提醒我")
        expect(panel.get_by_role("button", name="停用提醒")).to_have_count(0)
        shot("10-reopened")
        remember()
        click("撤回讨论")
        expect(editor).to_contain_text("提醒会一并停用")
        shot("11-confirm")
        withdrawn = save("确认撤回讨论")
        assert withdrawn["status"] == "withdrawn" and not withdrawn["pins"]
        expect(panel).to_contain_text("已撤回")
        shot("12-withdrawn")
    else:
        click("查看全部想法")
        group = page.locator("section.mv9-task-section").filter(has_text="已撤回")
        original = group.locator("button.wish-row").filter(has_text=FIRST)
        activate(original)
        expect(panel.or_(original.locator(".card-desc")).first).to_be_visible()
        shot("13-one-click")
        opened = panel.is_visible()
        report["openedAfterOneClick"] = opened
        report["titleVisibleAfterOneClick"] = FIRST in (panel if opened else original).inner_text()
        if not opened:
            if width < 800:
                original.tap()
                original.tap()
            else:
                original.dblclick()
        expect(panel).to_contain_text("已撤回，仅保留记录。")
        for name in ("修改想法", "下次提醒我", "添加做法"):
            expect(panel.get_by_role("button", name=name, exact=True)).to_have_count(0)
        history = panel.locator(".wish-history")
        activate(history.locator("summary"))
        for text in (WHY, RESULT, "已停用", "撤回这次讨论"):
            expect(history).to_contain_text(text)
        expect(history.locator(".wish-event")).to_have_count(10)
        shot("14-history")
        click("返回")
        absent("再看看读书计划，今天读哪本？")
        report["absentAfterWithdrawalAndRestart"] = True
        shot("15-no-reminder")
    assert not errors and not blocked and set(posts) <= {"deliberations", "events"}
    report["posts"].append(posts)
    labels = clicks.json_value()
    assert owner not in str(labels)
    report["clicksAfterConnection"].append(labels)
    page.close()


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path, help="new private evidence directory")
    parser.add_argument("--width", type=int, choices=(320, 390, 1366), default=390)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        folder = Path(tmp)
        kit = folder / "zhan-local"
        if args.package.is_dir():
            shutil.copytree(args.package, kit, symlinks=True)
        else:
            with ZipFile(args.package) as archive:
                archive.extractall(folder)
        manifest = (kit / "manifest.json").read_bytes()
        report = dict(revision=json.loads(manifest)["revision"], manifestSha256=sha256(manifest).hexdigest(),
                      width=args.width, connections=0, posts=[], clicksAfterConnection=[])
        if args.package.is_file():
            with args.package.open("rb") as data:
                report["zipSha256"] = file_digest(data, "sha256").hexdigest()
        for step in range(1, 5):
            with serve(folder, sys.executable, default_home=True) as (url, owner):
                browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
                report["chromium"] = browser.version
                try:
                    visit(browser, url, owner, args.width, step, args.output, report)
                finally:
                    browser.close()
            work = folder / "newuser/.local/share/zhan-trial/work"
            assert work.is_dir() and not list(work.glob("goals/*/meta.json")) and not list(work.glob("private/units/*"))
            print("Visit", step, "passed. Browser and local service closed, no goals.")
        (args.output / "result.json").write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n")
        print("PASS", report["revision"], args.output)


if __name__ == "__main__":
    main()
