from localui import session,sys,expect
import re
def check(p):
    def tap(name): p.get_by_role("button",name=name,exact=True).tap()
    def open_chat():
        tap("菜单与对话")
        tap("打开对话 · 创作 · 脉络")
        expect(p.get_by_role("region",name="对话空间")).to_be_visible()
        p.wait_for_timeout(500)
    tap("打开快捷轮盘")
    tap("全局")
    title=p.get_by_role("heading",name="全局",exact=True)
    expect(title).to_be_visible()
    open_chat()
    print(p.locator("body").aria_snapshot())
    p.keyboard.press("Escape")
    expect(title).to_be_visible()
    print("键盘方式能回到全局")
    open_chat()
    p.screenshot(path="chat.png")
    target=p.get_by_role("button",name=re.compile("退出|返回|关闭|收起|回到|回工作台|[×✕←]"))
    assert target.count()==1,"未定位到直接退出对话的入口，复核 chat.png"
    target.tap()
    expect(title).to_be_visible()
    expect(p.get_by_role("region",name="对话空间")).to_be_hidden()
    print("轻点即回到全局")
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
