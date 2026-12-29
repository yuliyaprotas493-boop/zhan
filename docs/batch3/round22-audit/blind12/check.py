from localui import session,sys,expect
import re
def check(p):
    def button(t):return p.get_by_role("button",name=t,exact=True)
    button("菜单与对话").click()
    button("成员名册").click()
    heading=p.get_by_text(re.compile("^常驻 BOT")).first
    first=button("Muse（总指挥）")
    last=button("工部二席（工程）")
    local=button("项目汇总负责人")
    def toggle():
        control=p.get_by_role("button",name=re.compile("常驻 BOT|收起|展开"))
        (control if control.count()==1 else heading).click()
        p.wait_for_timeout(500)
    expect(heading).to_be_visible()
    if not first.is_visible():toggle()
    expect(first).to_be_visible()
    expect(last).to_be_visible()
    heading.scroll_into_view_if_needed()
    heading.hover()
    p.mouse.wheel(0,560)
    p.wait_for_timeout(400)
    def state(name):
        p.screenshot(path=name+".png")
        print(name,p.locator("body").aria_snapshot())
        return local.bounding_box()["y"]-heading.bounding_box()["y"]
    before=state("opened")
    toggle()
    after=state("attempt")
    print("后续名单与组标题间距",before,after)
    assert not first.is_visible() and not last.is_visible() and after<before,"名单未收起"
    expect(local).to_be_enabled()
    toggle()
    expect(first).to_be_visible()
    expect(last).to_be_visible()
    state("restored")
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
