"""Compare two installed order readers. Open only the existing project directly.
The personal continuation grant stays bound to its original installation.
"""
from pathlib import Path
from hashlib import sha256
from playwright.sync_api import sync_playwright,expect
from test_zhan_project_kit import connected,serve,run,details
from test_zhan_project_switch import shot
import json,sys,os
os.umask(0o077)
base=Path(__file__).resolve().parent
name,sha=sys.argv[1:3]
out=base/name
out.mkdir()
app=base/("zhan-project-"+sha)/"zhan-project/start.py"
old=base/"zhan-project-f8aff785/zhan-project/start.py"
root=base/"zm16-work/.local/share/zhan"
project,=root.glob("zhan-projects-*/*/project")
req=json.loads((base/"zm16-opening/sent.json").read_bytes())
goal=req["goal"]
d=project/"work/goals"/goal
grant=root/"personal/continued-projects.sqlite3"
def digest(path):
    return sha256(path.read_bytes()).hexdigest()
def snapshot():
    assert json.loads((d/"order-1.json").read_text())==req["ticket"]
    assert json.loads((d/"trial-1.json").read_text())=="0301324a60614be3b7d22b5b632c9c3bf37a868b09d986d2026ca1a8eaca86b5"
    assert not any((d/n).exists() for n in ("meta.json","acceptance.json","decision-1.json","requested-2.json","approved-plan.json"))
    return dict(grant=digest(grant),order={p.name:digest(p) for p in sorted(d.glob("*.json"))})
before=snapshot()
row=dict(check=run(app,"check"),old=run(old,"orders","--data",project),
         current=run(app,"orders","--data",project),evidence=before)
assert row["check"]["revision"].startswith(sha)
assert row["current"]==dict(limit=1,goals=[dict(goal=goal,stage="独审尚无结论 · 第 1 轮")]),row["current"]
assert row["old"]["goals"][0]["goal"]==goal
def save():
    (out/"report.json").write_text(json.dumps(row,ensure_ascii=False,indent=2)+"\n")
save()
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
    try:
        row.update(browser=browser.version,width=390)
        with serve(app,project,timeout=100) as link,connected(browser,link,390) as (page,posts):
            try:
                expect(page.locator("body")).to_contain_text("证据不足，未通过",timeout=65000)
                expect(page.locator("body")).to_contain_text("交付进度 40%")
                row["liveDispatch"]=page.evaluate("async()=> (await fetch('/api/stage-e/integration',{cache:'no-store'})).json()")["liveDispatch"]
                assert row["liveDispatch"] is False
                shot(page,out/"01-progress.png")
                page.get_by_role("button",name="查看分工与进度",exact=True).first.click()
                detail=page.get_by_role("dialog",name="详情",exact=True)
                expect(detail).to_contain_text("系统不会重复派发",timeout=40000)
                expect(detail).to_contain_text(req["original"])
                shot(page,out/"02-status.png")
                page.get_by_text("分工与施工记录",exact=True).first.click(timeout=40000)
                lines=page.locator("details.order-records[open]").first
                expect(lines).to_contain_text("共 6024 个词元",timeout=40000)
                expect(lines).to_contain_text("调用 2 次")
                expect(lines).to_contain_text("输入 5777，输出 247")
                expect(lines).to_contain_text("用时 2605.595 秒")
                expect(lines).to_contain_text("这份记录不能用于交付")
                expect(lines).to_contain_text("已合计原答复和一次补证审阅的用量")
                expect(page.get_by_role("button",name="签收本次交付",exact=True)).to_have_count(0)
                row["usage"]=[s for s in lines.inner_text().splitlines() if any(t in s for t in ("独审调用","词元","一次补证","不能用于交付"))]
                lines.locator("p").filter(has_text="共 6024 个词元").first.scroll_into_view_if_needed()
                shot(page,out/"03-usage.png")
                row["posts"]=posts[:]
                assert posts==["launch"],posts
            except Exception:
                shot(page,out/"interrupted.png")
                raise
    finally:
        browser.close()
row["after"]=run(app,"orders","--data",project)
assert row["after"]==row["current"] and snapshot()==before
row.update(unchanged=True)
save()
print(row["old"],row["current"],row["posts"],row["usage"],row["unchanged"],flush=True)
