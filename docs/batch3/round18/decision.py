"""Use the signed R17 rehearsal only. Never accept, approve, purchase or invent a quote."""
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sys
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "round17"))
from browser import serve

WHY = "演练输入：两种价格一样，我更在意能否按月退出。"
OBS = "演练反馈：服务方要求一次付清，不能按月退出。"
ASK = "请帮我比较这几种方案的总成本"
DIGEST = "3882281eb0912455dfa9bf44ea717d7f8fd0c859069c31bb20e12368526b8e5f"


def guard(work):
    assert json.loads((work / "authority.json").read_bytes())["rehearsal"] is True
    meta, = work.glob("goals/*/meta.json")
    assert not (meta.parent / "acceptance.json").exists()
    assert json.loads(meta.read_bytes())["text"] == ASK
    files = [meta, *work.glob("private/units/*/runtime/receipts/*.json"),
             *work.glob("private/review-requests/*.json"), *work.glob("private/review-requests/*.sig")]
    assert len(files) == 24
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in files}


def run(browser, case, shots, width, month):
    server, url, tty = serve(case)
    try:
        page = browser.new_page(viewport=dict(width=width, height=680 if width <= 320 else 850),
                                is_mobile=width < 800, has_touch=width < 800, timezone_id="Asia/Shanghai")
        page.set_default_timeout(10000)
        posts, errors, statuses = [], [], []
        page.on("dialog", lambda d: (errors.append(d.type), d.dismiss()))
        page.on("pageerror", lambda e: errors.append(type(e).__name__))

        def record(r):
            u = urlsplit(r.url)
            if u.scheme == "http":
                if u.netloc != urlsplit(url).netloc or "launch=" in u.query:
                    errors.append("unexpected destination")
                if r.request.method == "POST":
                    posts.append(u.path.split("/")[-1])
                    statuses.append(r.status)
        page.on("response", record)
        try:
            page.goto(url, wait_until="commit")
        except Exception:
            raise RuntimeError("could not open one-time link") from None

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        def shot(label):
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.locator(".sheet-body:visible,.discussion:visible,.input-sheet:visible").evaluate_all(
                "(list) => list.every(e => e.scrollWidth <= e.clientWidth + 1)")
            page.screenshot(path=shots / f"{width}-{label}.png", animations="disabled")

        def record_change(label):
            with page.expect_response(lambda r: r.url.endswith("/events") and r.request.method == "POST") as res:
                click(label)
            note = res.value.json()
            assert res.value.status == 200 and note["actionAllowed"] is False
            expect(page.locator(".wish-editor")).to_have_count(0)
            return note

        click("查看交付")
        slider = page.get_by_role("slider", name="使用月数")
        expect(slider).to_be_visible()
        if month == 6:
            page.get_by_role("button", name="6 个月", exact=False).click()
        elif month == 12:
            slider.press("End")
        expect(slider).to_have_value(str(month))
        first = None
        for n in range(2):
            start = monotonic()
            with page.expect_response(lambda r: r.url.endswith("/from-costs")) as res:
                click(f"按 {month} 个月讨论怎么选")
            note = res.value.json()
            assert res.value.status == 200 and note["actionAllowed"] is False, (res.value.status, note.get("error"))
            snap = note["costSnapshot"]
            assert snap["months"] == month and snap["original"] == ASK and snap["artifactSha256"] == DIGEST
            assert snap["best"] == {3:["租用"],6:["租用","购入"],12:["购入"]}[month]
            expect(page.get_by_text(note["text"], exact=True).first).to_be_visible()
            print(width, month, "months", n, "revision", note["revision"], "open ms",
                  round((monotonic()-start)*1000, 2), "selected", note["selected"], flush=True)
            if n:
                assert note["id"] == first
                break
            first = note["id"]
            page.get_by_text("核对当时的 3 份报价和出处", exact=True).click()
            expect(page.locator(".discussion")).to_contain_text(DIGEST)
            shot("source")
            click("回到成本报告")
            expect(slider).to_have_value(str(month))
            shot("term")
        if month == 6:
            if not note["selected"]:
                expect(page.locator(".discussion")).to_contain_text("并列最低")
                shot("compare")
                row = page.locator(".wish-candidate").filter(has_text="租用")
                row.get_by_role("button", name="考虑这个").click()
                page.locator(".wish-editor textarea").fill(WHY)
                note = record_change("记下这次选择")
                assert note["reason"] == WHY and note["selected"] == "租用"
            if not note["outcomes"]:
                click("记录实际结果")
                page.get_by_label("与预期相比").select_option("refuted")
                page.locator(".wish-editor textarea").fill(OBS)
                note = record_change("保存结果")
            assert note["needsReview"] and note["outcomes"][0]["verified"] is False
            expect(page.locator(".discussion")).to_contain_text("值得重新考虑")
            expect(page.locator(".discussion")).to_contain_text(OBS)
            shot("feedback")
            page.locator(".wish-history summary").click()
            with page.expect_download() as out:
                click("下载讨论记录")
            target = shots/"personal.txt"
            out.value.save_as(target)
            assert all(t in target.read_text() for t in (DIGEST, ASK, WHY, OBS, "¥3,100", "演练报价乙"))
        else:
            assert not note["selected"] and note["revision"] == 1 and not note["outcomes"]
            expect(page.locator(".discussion")).not_to_contain_text(WHY)
            expect(page.locator(".discussion")).not_to_contain_text(OBS)
            shot("consider")
        assert all(s == 200 for s in statuses) and set(posts) <= {"launch", "from-costs", "events"}
        assert not errors and posts.count("from-costs") == 2
        assert all(v not in str(page.evaluate("[...Object.values(localStorage),...Object.values(sessionStorage)]"))
                   for v in (WHY, OBS, DIGEST))
        print("PASS", posts, "no confirmation, purchase, approval or acceptance", flush=True)
        page.close()
    finally:
        if server.poll() is None:
            server.send_signal(signal.SIGINT)
        assert server.wait(timeout=10) == 0
        os.close(tty)


if __name__ == "__main__":
    case, shots = map(lambda arg: Path(arg).resolve(), sys.argv[1:3])
    shots.mkdir(exist_ok=True)
    work = case / "demo/work"
    before = guard(work)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        print("Chromium", browser.version)
        for width, months in [(390,6), (320,3), (1366,12), (390,6)]:
            run(browser, case, shots, width, months)
            assert before == guard(work)
        browser.close()
    print("Original metadata, all five receipts and nine approval pairs unchanged.")
