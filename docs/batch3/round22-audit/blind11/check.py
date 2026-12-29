from localui import session,sys,expect
import re
def check(p):
    def button(t):return p.get_by_role("button",name=t,exact=True)
    def click(t):button(t).click()
    ideas=["学游泳","养花","练琴"]
    for t in ideas:
        click("记一件事")
        p.get_by_role("textbox").fill(t)
        click("仅讨论")
        if t==ideas[0]:click("暂时放下")
        click("返回")
        expect(button(t)).to_be_visible()
    def observe(a,b):
        p.wait_for_timeout(500)
        for t in ideas:expect(button(t)).to_be_visible()
        print(p.locator("body").aria_snapshot())
        p.screenshot(path=f"list{a}.png")
        text=p.get_by_role("main").inner_text()
        return all(re.search(title+r"[^\d]{0,6}"+str(count),text) for title,count in [("还在考虑",a),("暂时放下",b)])
    before=observe(2,1)
    button(ideas[1]).dblclick()
    p.wait_for_timeout(400)
    print(p.locator("body").aria_snapshot())
    click("暂时放下")
    click("返回")
    after=observe(1,2)
    for t in ideas:
        button(t).dblclick()
        expect(p.get_by_role("heading",name=t,exact=True)).to_be_visible()
        click("返回")
    print("三条均可打开，分组数字匹配",before,after)
    assert before and after,"没有找到分组数量"
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
