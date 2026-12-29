from pathlib import Path
import sys,re
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"blind12"))
from localui import session,expect,urlsplit
with session(sys.argv[1]) as p:
    p.set_viewport_size({"width":320,"height":640})
    writes=[]
    p.on("request",lambda r:writes.append(r.method) if r.method!="GET" else None)
    b=lambda s:p.get_by_role("button",name=s,exact=True)
    b("菜单与对话").tap()
    b("成员名册").tap()
    section=lambda n:p.get_by_role("region",name=n,exact=True)
    bots=section("常驻 BOT")
    toggle=bots.get_by_role("button",name=re.compile("常驻 BOT"))
    expect(toggle).to_have_attribute("aria-expanded","true")
    full=bots.aria_snapshot()
    assert full.count("候选 · 未上岗")==14
    toggle.press("Space")
    expect(toggle).to_have_attribute("aria-expanded","false")
    expect(bots.get_by_role("button")).to_have_count(1)
    expect(section("常设席位").get_by_role("button")).to_have_count(7)
    expect(section("本地执行成员").get_by_role("button")).to_have_count(5)
    toggle.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded","true")
    assert full==bots.aria_snapshot()
    print("14 restored in original order. Other sets unchanged.")
    toggle.tap()
    b("项目汇总负责人").tap()
    p.wait_for_timeout(700)
    print(p.locator("body").aria_snapshot()[:500])
    assert not writes
    print("No writes")
