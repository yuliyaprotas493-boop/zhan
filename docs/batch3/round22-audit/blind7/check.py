from localui import session,expect,sys

def check(p):
    menu=p.get_by_role("button",name="菜单与对话",exact=True)
    drawer=p.get_by_role("complementary",name="工具抽屉")
    heading=p.get_by_role("heading",name="任务",exact=True)
    def focused():
        active=p.locator(":focus")
        return active.aria_snapshot() if active.count() else "无控件焦点"
    def on_menu():
        return menu.and_(p.locator(":focus")).count()==1
    expect(heading).to_be_visible()
    for i in range(16):
        if on_menu(): break
        p.keyboard.press("Tab")
        print("Tab",focused())
    expect(menu).to_be_focused()
    p.keyboard.press("Enter")
    expect(drawer).to_be_visible()
    p.wait_for_timeout(500)
    print("Enter",drawer.aria_snapshot())
    p.keyboard.press("Escape")
    expect(drawer).to_be_hidden()
    expect(heading).to_be_visible()
    p.wait_for_timeout(750)
    print("Esc 已关闭抽屉，回到任务页，焦点为",focused())
    restored=on_menu()
    p.keyboard.press("Enter")
    p.wait_for_timeout(750)
    print("直接按 Enter 后",p.locator("body").aria_snapshot())
    assert restored,"Esc 后焦点未回到原按钮"
    expect(drawer).to_be_visible()

if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
