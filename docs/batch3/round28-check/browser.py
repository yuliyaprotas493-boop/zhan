"""Isolated presentation checks. Vite build, Chromium in a fresh profile, no network or server."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from projection import sample, edit
from history import pairs


def build():
    shutil.copyfile(HERE / "sample.tsx", "sample.tsx")
    Path("index.html").write_text("""<!doctype html><html lang="zh-CN"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0}</style><div id="app"></div><script type="module" src="./sample.tsx"></script></html>""")
    subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--base", "./", "--logLevel", "warn"], check=True)
    dist = Path("dist/assets")
    js, = dist.glob("*.js")
    css, = dist.glob("*.css")
    return js.read_text(), css.read_text()


def profiles():
    with sample() as f:
        unclosed = f.profile()
        f.close_review()
        approved = f.profile()
        edit(f, f.reviewer, "pause")
        paused = f.profile()
        assert all("experienceReviews" not in row for row in (unclosed, paused))
        assert approved.get("experienceReviews") == [{"goalId": f.gid, "count": 1}]
        return unclosed, approved, paused, f.gid


def check_profile(page, width, rows):
    unclosed, approved, paused, gid = rows
    page.evaluate("p=>window.mountProfile(p)", unclosed)
    panel = page.get_by_role("region", name="成员档案")
    review = panel.get_by_role("region", name="本项目经验复核")
    refresh = panel.get_by_role("button", name="刷新档案")
    panel.get_by_text("尚无本项目的执行记录。").wait_for()
    assert not review.count()
    page.evaluate("p=>{window.profile=p}", approved)
    refresh.click()
    review.get_by_text("为其他成员复核并确认 1 条经验").wait_for()
    assert "该成员积累的候选经验 0 条，已确认 0 条。" in panel.inner_text()
    assert "尚无本项目的执行记录。" in panel.inner_text()
    assert "复核经验和审核交付分别记录。" in review.inner_text()
    assert gid not in panel.inner_text() and approved["id"] not in panel.inner_text()
    assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth")
    button = review.get_by_role("button", name="查看原任务 →")
    assert button.bounding_box()["height"] >= 44
    if width <= 390:
        button.tap()
    else:
        button.focus()
        button.press("Enter")
    assert page.evaluate("window.opens") == [gid]
    if width == 390 and os.environ.get("SAVE_SAMPLES") == "1":
        page.screenshot(path=HERE / "profile.png")
    page.evaluate("p=>{window.profile=p}", paused)
    refresh.click()
    review.wait_for(state="detached")
    panel.get_by_text("已暂停", exact=True).wait_for()
    assert page.evaluate("window.opens") == [gid]
    print(width, "unclosed, closed, one correct callback, paused and refreshed", flush=True)


def check_versions(page, width, reports):
    for index, (first, second) in enumerate(reports):
        passed = second["decision"] == "pass"
        view = None
        calls = first["calls"] + second["calls"]
        reviews = [dict(attempt=row["version"], reason=row["reason"], decision=row["decision"])
                   for row in (first, second)]
        change = dict(original=first["original"], calls=calls, roles=[], attempt=2, model="历史摘录",
                      phase="delivery" if passed else "blocked", summary="历史报告摘录，未连接现场。",
                      roundReviews=reviews, feedback=first["reason"] if passed else second["reason"])
        if passed:
            change.update(review=second["reason"], paths=second["paths"])
            view = dict(status="completed", projectDelivery=dict(verified=True, accepted=False),
                        deliverable=dict(present=True, change={k: second[k] for k in ("forward", "trial")}))
        page.evaluate("([change,view])=>window.mountChange(change,view)", [change, view])
        first_reason = first["reason"]
        second_reason = second["reason"]
        body = page.locator(".mv9-app")
        if not passed:
            parts = page.get_by_role("region", name="两次退回意见").locator("p")
            parts.first.wait_for()
            assert parts.count() == 2
            for i, reason in enumerate((first_reason, second_reason)):
                assert parts.nth(i).inner_text().split(maxsplit=3) == ["第", str(i+1), "版退回", reason]
            if width == 390 and os.environ.get("SAVE_SAMPLES") == "1":
                page.screenshot(path=HERE / "both.png")
        else:
            previous = page.get_by_text("上一版为什么退回", exact=True)
            previous.wait_for()
            assert not page.get_by_role("region", name="两次退回意见").count()
            assert first_reason not in body.inner_text()
            assert "第 2 版功能独审结论" in body.inner_text()
            previous.click()
        text = body.inner_text()
        assert text.count(first_reason) == text.count(second_reason) == 1
        orders = page.locator("details.order-records")
        if not orders.evaluate("e=>e.open"):
            orders.locator("summary").first.click()
        text = orders.inner_text()
        totals = (982, 1419) if not passed else (727, 1171)
        assert f"累计已核账 6 次，共 {sum(totals)} token" in text
        for i, count in enumerate(totals, 1):
            assert f"第 {i} 版 已核账 3 次，共 {count} token" in " ".join(text.split())
        assert text.count("第 1 次调用") == 2
        assert body.evaluate("e=>e.scrollWidth<=e.clientWidth")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print(width, [r["decision"] for r in reviews], "two exact reasons, token sums", totals, flush=True)
        if not passed:
            legacy = {k:v for k,v in change.items() if k!="roundReviews"}
            legacy["calls"] = [{k:v for k,v in call.items() if k!="attempt"} for call in calls]
            page.evaluate("c=>window.mountChange(c,null)", legacy)
            parts.first.wait_for(state="detached")
            feedback = page.locator(".change-brief").inner_text()
            assert second_reason in feedback and first_reason not in feedback
            print(width, "Legacy latest reason labelled", feedback.split(second_reason)[0].strip(), flush=True)
            assert "第 1 版退回意见" not in feedback
            current = dict(change, phase="preparing", feedback=first_reason, roundReviews=reviews[:1], calls=first["calls"])
            page.evaluate("c=>window.mountChange(c,null)", current)
            page.get_by_text("第 1 版退回意见", exact=True).wait_for()
            text = body.inner_text()
            assert text.count(first_reason) == 1 and second_reason not in text
            print(width, "second version in preparation, only first reason", flush=True)


def main():
    assert Path("node_modules").is_symlink()
    assets = build()
    rows = profiles()
    reports = pairs()
    issues = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                     args=["--disable-background-networking", "--disable-dev-shm-usage"])
        try:
            print("Chromium", browser.version)
            for width in (320, 390, 1366):
                with browser.new_context(viewport={"width":width, "height":844}, has_touch=width<=390,
                                         offline=True, service_workers="block") as ctx:
                    ctx.route("**/*", lambda route: (issues.append(route.request.url), route.abort()))
                    page = ctx.new_page()
                    page.set_default_timeout(3000)
                    page.on("pageerror", lambda err: issues.append(str(err)))
                    page.on("console", lambda msg: issues.append(msg.text) if msg.type=="error" else None)
                    page.set_content('<!doctype html><html lang="zh-CN"><body style="margin:0"><div id="app"></div>')
                    page.add_style_tag(content=assets[1])
                    page.add_script_tag(content=assets[0], type="module")
                    page.wait_for_function("window.mountProfile!==undefined")
                    check_profile(page, width, rows)
                    check_versions(page, width, reports)
                    assert not issues, issues
        finally:
            browser.close()
    assert not issues, issues
    print("No page errors, console errors or network requests")


if __name__ == "__main__":
    main()
