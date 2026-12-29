from localui import session,sys,expect
def check(p):
    def b(t):return p.get_by_role("button",name=t,exact=True)
    b("说说我的想法").click()
    box=p.get_by_role("textbox")
    box.fill("想练习画画")
    box.press("Enter")
    p.keyboard.insert_text("每天半小时")
    raw="想练习画画\n每天半小时"
    expect(box).to_have_value(raw)
    print("普通换行通过",repr(box.input_value()))
    p.screenshot(path="before.png")
    box.press("Control+Enter")
    p.wait_for_timeout(1300)
    print("Ctrl+Enter",p.locator("body").aria_snapshot())
    p.screenshot(path="shortcut.png")
    shortcut=p.get_by_role("dialog").is_visible() and b("修改想法").is_visible()
    if not shortcut and b("仅讨论").is_visible():
        print("快捷方式未生效，改用仅讨论按钮对照")
        b("仅讨论").click()
    expect(b("修改想法")).to_be_visible()
    expect(p.get_by_role("dialog")).to_contain_text("未开始执行")
    expect(p.get_by_role("dialog")).to_contain_text("想练习画画")
    expect(p.get_by_role("dialog")).to_contain_text("每天半小时")
    print(p.locator("body").aria_snapshot())
    p.screenshot(path="discussion.png")
    b("返回").click()
    expect(p.get_by_role("main").get_by_role("button",name="想练习画画")).to_have_count(1)
    print(p.locator("body").aria_snapshot())
    assert shortcut,"需要额外鼠标点击才能进入仅讨论"
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
