"""Private extracted trial, two V9 visits, no source workspace or network access."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_zhan_local_kit import connect, serve

FIRST = "我在考虑家庭机器人，先做家庭巡检还是物品整理？"
WHY = "演练理由，原有设备可能能复用。"
RESULT = "演练时发现，旧传感器只对门口有效，无法覆盖房间。"
NEXT = "家庭机器人下一步可以做哪些低成本验证？"


def exercise(folder, browser, width, shots):
    posts, errors = [], []
    for visit in (1, 2):
        with serve(folder, sys.executable) as (url, owner):
            page, blocked = connect(browser, url, owner, width)
            page.on("pageerror", lambda e: errors.append(type(e).__name__))
            page.on("dialog", lambda d: (errors.append(d.type), d.dismiss()))
            page.on("request", lambda r: posts.append(urlsplit(r.url).path.split("/")[-1])
                    if r.method == "POST" else None)

            def shot(name):
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert page.locator(".sheet-body:visible,.discussion:visible,.input-sheet:visible").evaluate_all(
                    "(rows) => rows.every(el => el.scrollWidth <= el.clientWidth + 1)")
                page.screenshot(path=shots / f"{width}-{name}.png", animations="disabled")

            def click(title):
                page.get_by_role("button", name=title, exact=True).click()

            def save(label):
                with page.expect_response(lambda r: r.url.endswith("/events") and r.request.method == "POST") as ev:
                    click(label)
                view = ev.value.json()
                assert ev.value.status == 200 and view["actionAllowed"] is False
                expect(page.locator(".wish-editor")).to_have_count(0)
                return view

            def create(text):
                page.get_by_label("记一件事").click()
                page.locator("#wish").fill(text)
                with page.expect_response(lambda r: r.url.endswith("/deliberations") and r.request.method == "POST") as ev:
                    click("仅讨论")
                assert ev.value.status == 200 and ev.value.json()["original"] == text
                expect(page.get_by_text("仅在本项目讨论，未开始执行。")).to_be_visible()
                return ev.value.json()

            if visit == 1:
                assert not create(FIRST)["reminderMatches"]
                save("加入「家庭巡检」")
                click("考虑这个")
                page.locator(".wish-editor textarea").fill(WHY)
                save("记下这次选择")
                click("记录实际结果")
                page.get_by_label("与预期相比").select_option("refuted")
                page.locator(".wish-editor textarea").fill(RESULT)
                row = save("保存结果")
                assert row["needsReview"] and not row["pins"]
                click("下次提醒我")
                field = page.get_by_label("下次提到什么时提醒你？")
                field.fill("？")
                expect(page.get_by_role("button", name="保存提醒", exact=True)).to_be_disabled()
                field.fill("家庭机器人")
                shot("setting")
                row = save("保存提醒")
                assert row["pins"] == [dict(outcomeRevision=4, trigger="家庭机器人")]
                expect(page.get_by_text("提到「家庭机器人」时提醒", exact=True)).to_be_visible()
                shot("source")
            else:
                row = create(NEXT)
                assert WHY not in str(row) and len(row["reminderMatches"]) == 1
                match, = row["reminderMatches"]
                assert match["text"] == RESULT and match["verified"] is False and match["impact"] == "refuted"
                expect(page.locator(".wish-recalled")).to_contain_text(RESULT)
                shot("recall")
                click("回看原讨论")
                expect(page.get_by_text(FIRST, exact=True)).to_be_visible()
                row = save("停用提醒")
                assert row["pins"] == []
                click("回到刚才的想法")
                expect(page.get_by_text(NEXT, exact=True)).to_be_visible()
                expect(page.locator(".wish-recalled")).to_have_count(0)
                expect(page.locator(".discussion")).not_to_contain_text(RESULT)
                shot("stopped")
                page.locator(".wish-history summary").click()
                with page.expect_download() as dl:
                    click("下载讨论记录")
                target = folder / "personal.txt"
                dl.value.save_as(target)
                assert NEXT in target.read_text() and RESULT not in target.read_text() and WHY not in target.read_text()
            assert not blocked and not errors
            stored = page.evaluate("[...Object.values(localStorage), ...Object.values(sessionStorage)]")
            assert not any(text in str(stored) for text in (FIRST, NEXT, RESULT, WHY, owner))
            page.close()
        work = folder / "demo" / "work"
        assert not list(work.glob("goals/*/meta.json")) and not list(work.glob("private/units/*"))
    assert posts == ["deliberations"] + ["events"] * 4 + ["deliberations", "events"], posts
    print(browser.version, width, "PASS two visits, opt-in, scope, recall, return, forget, private export, 0 goals")


def main():
    trial, shots = map(Path, sys.argv[1:])
    shots.mkdir(parents=True, exist_ok=True)
    print("Kit", sha256(trial.read_bytes()).hexdigest())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        for width in (390, 320, 1366):
            with TemporaryDirectory() as home, ZipFile(trial) as archive:
                folder = Path(home)
                archive.extractall(folder)
                exercise(folder, browser, width, shots)
        browser.close()


if __name__ == "__main__":
    main()
