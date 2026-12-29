from localui import session,sys,expect
def check(p):
    def b(t):return p.get_by_role("button",name=t,exact=True)
    def fill(t):p.get_by_role("textbox").fill(t)
    examples=[("周一怎么上班",["坐公交","骑车"],0),("周末去哪",["美术馆","植物园"],1)]
    for title,opts,i in examples:
        b("记一件事").click()
        fill(title)
        b("仅讨论").click()
        for opt in opts:
            b("添加做法").click()
            fill(opt)
            b("加入比较").click()
            expect(p.get_by_text(opt,exact=True)).to_be_visible()
        b("考虑这个").nth(i).click()
        expect(p.get_by_text("这次倾向于",exact=False)).to_contain_text(opts[i])
        b("记下这次选择").click()
        expect(b("记录实际结果")).to_be_visible()
        b("返回").click()
        expect(p.get_by_text("有了选择",exact=False)).to_be_visible()
    p.wait_for_timeout(600)
    p.screenshot(path="choices.png")
    print(p.locator("body").aria_snapshot())
    text=p.get_by_role("main").inner_text()
    results=[]
    for title,opts,i in examples:
        results.append(title in text and opts[i] in text)
        p.get_by_text(title,exact=False).first.dblclick()
        expect(b("记录实际结果")).to_be_visible()
        print(p.get_by_role("dialog").inner_text())
        expect(p.get_by_role("dialog")).to_contain_text("你选了「"+opts[i]+"」")
        b("返回").click()
    print("列表中能看到对应选择",results)
    assert all(results),"列表没有直接显示已选做法"
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
