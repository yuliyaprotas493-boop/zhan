"""Controlled V9 owner exercise. Isolated rehearsal only, no real-world claims or owner acceptance."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

WISH = ("我想成立一家专门研发家庭机器人的公司，先研究最有潜力的方向，尽量利用现有资源，控制风险。\n"
        "先做家庭巡检还是物品整理？不采购，不接触设备。")
A, B = "家庭巡检", "物品整理"
SOURCE = "演练笔记甲"
PRO = "演练假设，屋内已有可用的传感器。"
CON = "演练反例，设备可能没有得到所有家庭成员的同意。"
OUTCOME = "演练反馈，原有设备并不适用于预想的场景。"


def run(root, browser, shots, width):
    project, work = root / "input", root / "work"
    project.mkdir()
    (project / "one").write_text("only check this sample")
    (project / "two").write_text("only check this sample")
    args = [sys.executable, "-m", "stage_e.project_server", "--workspace", str(work),
            "--project", str(project), "--reviewer", "docs/batch3/round6/evidence/review/reviewer6.json",
            "--port", "0", "--rehearsal", "--organization", str(root / "org"), "--manage-seats",
            "--duplicates", "--deliberations"]
    page = browser.new_page(viewport={"width": width, "height": 844 if width < 1000 else 930},
                            is_mobile=width < 1000, has_touch=width < 1000, timezone_id="Asia/Shanghai")
    page.set_default_timeout(7500)
    errors, posts, runs = [], [], []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("dialog", lambda d: (errors.append(d.message), d.dismiss()))

    def record(req):
        loc = urlsplit(req.url)
        assert loc.hostname == "127.0.0.1" and "token=" not in loc.query
        if req.method == "POST":
            posts.append(loc.path.split("/")[-1])

    page.on("request", record)

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def shot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.locator(".sheet-body:visible,.discussion:visible,.input-sheet:visible").evaluate_all(
            "(rows) => rows.every(el => el.scrollWidth <= el.clientWidth + 1)")
        if width == 390:
            page.screenshot(path=shots / (name + ".png"), animations="disabled")

    def start():
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True)
        runs.append(proc)
        url = proc.stdout.readline().split()[0]
        page.goto(url)
        click("连接本机工作台")
        page.get_by_placeholder("输入连接密钥").fill(json.loads((work / ".owner").read_text()))
        click("连接")
        expect(page.get_by_text("任务", exact=True)).to_be_visible()

    def stop(proc):
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            proc.wait(timeout=10)
        proc.stdout.close()

    def save(label):
        with page.expect_response(lambda r: r.url.endswith("/events") and r.request.method == "POST") as reply:
            click(label)
        assert reply.value.status == 200, reply.value.status
        view = reply.value.json()
        assert view["original"] == WISH and view["actionAllowed"] is False
        expect(page.locator(".wish-editor")).to_have_count(0)
        return view

    def material(oppose=False):
        page.get_by_role("button", name="补材料").first.click()
        page.get_by_label("材料出处").fill(SOURCE)
        page.get_by_label("这份材料的作用").select_option("challenge" if oppose else "support")
        page.locator(".wish-editor textarea").fill(CON if oppose else PRO)
        return save("保存材料")

    def check_private():
        assert not list(work.glob("goals/*/meta.json")) and not list(work.glob("private/units/*"))
        assert "goals" not in posts
        stored = page.evaluate("[...Object.values(localStorage), ...Object.values(sessionStorage)]")
        assert not any(any(word in line for word in [A, PRO, SOURCE, OUTCOME]) for line in stored)

    try:
        start()
        expect(page.get_by_text("你想办成什么？")).to_be_visible()
        shot("welcome")
        click("说说我的想法")
        page.locator(".wish-form textarea").fill(WISH)
        shot("wish")
        with page.expect_response(lambda r: r.url.endswith("/deliberations") and r.request.method == "POST") as created:
            click("交给绽")
        assert created.value.status == 200 and created.value.json()["original"] == WISH
        expect(page.get_by_text("仅在本项目讨论，未开始执行。")).to_be_visible()
        shot("opening")
        save("加入「" + A + "」")
        save("加入「" + B + "」")
        assert material()["advice"]["candidates"][0]["support"] == 1
        page.get_by_role("button", name="考虑这个").first.click()
        page.locator(".wish-editor textarea").fill("先利用已有资源，避免提前采购。")
        assert save("记下这次选择")["selected"] == A
        assert material(True)["needsReview"]
        expect(page.get_by_text("值得重新考虑")).to_be_visible()
        shot("conflict")
        save("维持选择")
        click("记录实际结果")
        page.get_by_label("与预期相比").select_option("refuted")
        page.locator(".wish-editor textarea").fill(OUTCOME)
        view = save("保存结果")
        assert view["needsReview"] and view["outcomes"][-1]["verified"] is False
        check_private()
        assert save("暂时放下")["status"] == "paused"
        page.goto("about:blank")
        stop(runs[-1])
        start()
        click("查看全部想法")
        card = page.locator(".wish-row").first
        expect(card).to_contain_text(A)
        card.dblclick()
        expect(page.get_by_text("已暂停讨论。")).to_be_visible()
        restored = save("继续考虑")
        assert restored["selected"] == A and restored["outcomes"][0]["text"] == OUTCOME
        assert restored["evidence"][1]["text"] == CON
        shot("resumed")
        page.locator(".wish-history summary").click()
        with page.expect_download() as saving:
            click("下载讨论记录")
        saved = root / "history.txt"
        saving.value.save_as(saved)
        assert all(t in saved.read_text() for t in (WISH, A, B, SOURCE, OUTCOME, "选择前的建议"))
        page.locator(".wish-history summary").click()
        click("修改想法")
        page.locator(".wish-editor textarea").fill("先核实真实需求，不买设备。")
        revised = save("按新方向考虑")
        assert revised["selected"] is None and not revised["options"] and not revised["evidence"]
        click("撤回讨论")
        assert save("确认撤回讨论")["status"] == "withdrawn"
        click("返回")
        check_private()
        page.get_by_label("记一件事").click()
        page.locator(".wish-form textarea").fill("查找内容相同的文件")
        click("仅讨论")
        expect(page.get_by_text("仅在本项目讨论，未开始执行。")).to_be_visible()
        click("返回")
        check_private()
        page.get_by_label("记一件事").click()
        click("找重复文件")
        click("开始办理")
        expect(page.get_by_text("已送独审，通过后自动继续")).to_be_visible()
        assert len(list(work.glob("goals/*/meta.json"))) == posts.count("goals") == 1
        assert not list(work.glob("goals/*/acceptance.json"))
        assert not errors, errors
        print(width, "PASS", "review, evidence, reconsideration, restart, withdrawal, download, authorized dispatch",
              posts.count("events"), "edits", posts.count("goals"), "goal")
    except Exception:
        page.screenshot(path=shots / "failure.png", animations="disabled")
        print(page.locator("body").inner_text()[:550], "issues", errors[:2], "posts", posts)
        raise
    finally:
        page.close()
        for proc in runs:
            stop(proc)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        print(chrome.version)
        for screen in (390, 320, 1366):
            with tempfile.TemporaryDirectory() as folder:
                run(Path(folder), chrome, out, screen)
        chrome.close()
