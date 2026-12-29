"""Observe real cancellation, dismissal, persistence and local HTTP writes."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"blind8"))
from localui import session,expect,urlsplit


def check(page,width):
    page.set_viewport_size({"width":width,"height":844})
    print("Chromium",page.context.browser.version,width)
    actions=[]
    seen=[]
    page.on("request",lambda r:actions.append((r.method,urlsplit(r.url).path)) if r.method!="GET" else None)
    def go(text):
        target=page.get_by_role("button",name=text,exact=True)
        target.tap()
    def cancel(drop):
        before=len(seen)
        def handle(dialog):
            seen.append(dialog.type)
            if drop:dialog.accept()
            else:dialog.dismiss()
        page.once("dialog",handle)
        go("取消")
        page.wait_for_timeout(300)
        assert seen[before:]==["confirm"],seen
    go("说说我的想法")
    page.get_by_role("textbox").fill("周末去哪里")
    go("仅讨论")
    go("添加做法")
    page.get_by_role("textbox").fill("山里玩")
    go("加入比较")
    go("补材料")
    assert len(actions)==2 and actions[0]==("POST","/api/stage-e/deliberations") and actions[-1][1].endswith("/events")
    original=actions.copy()
    src=page.get_by_role("textbox",name="材料出处")
    note=page.get_by_role("textbox").last
    role=page.get_by_role("combobox",name="这份材料的作用")
    for s,n in [("日历",""),("","要下雨🌦️\n留意路滑")]:
        src.fill(s)
        note.fill(n)
        cancel(False)
        expect(src).to_have_value(s)
        expect(note).to_have_value(n)
        cancel(True)
        expect(src).to_be_hidden()
        expect(page.get_by_text("支持的出处 0 个，质疑的出处 0 个。",exact=True)).to_be_visible()
        go("补材料")
        expect(src).to_have_value("")
        expect(note).to_have_value("")
        assert actions==original
        print("Dismiss/accept, draft then blank; writes=0",repr((s,n)))
    role.select_option(label="需要警惕的问题")
    src.fill("本地预报")
    note.fill("路面湿滑🌧️")
    cancel(False)
    expect(role).to_have_value("challenge")
    expect(src).to_have_value("本地预报")
    expect(note).to_have_value("路面湿滑🌧️")
    note.fill("路面湿滑🌧️，带上雨鞋")
    assert actions==original
    with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/events")) as result:
        go("保存材料")
    assert result.value.ok and actions==original+[original[-1]]
    item,=result.value.json()["evidence"]
    assert item["text"]=="路面湿滑🌧️，带上雨鞋" and item["source"]=="本地预报" and item["position"]=="challenge"
    expect(page.get_by_text("支持的出处 0 个，质疑的出处 1 个。",exact=True)).to_be_visible()
    print("Dismiss, edit, save once. Server confirms only the edited challenge.")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")


if __name__=="__main__":
    with session(sys.argv[1]) as page:check(page,int(sys.argv[2]))
