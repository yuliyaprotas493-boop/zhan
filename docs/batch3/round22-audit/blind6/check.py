from localui import session,sys,expect
from playwright.sync_api import Page
titles=["想把读书会挪到周末","周末想骑行","书架整理"]
def check(p:Page):
    def button(s):
        return p.get_by_role("button",name=s,exact=True)
    for t in titles:
        button("记一件事").click()
        p.get_by_role("textbox").fill(t)
        button("仅讨论").click()
        button("返回").click()
        expect(button(t)).to_be_visible()
    print(p.locator("body").aria_snapshot())
    def matches(q):
        p.wait_for_timeout(800)
        actual=[t for t in titles if button(t).is_visible()]
        expected=[t for t in titles if q in t]
        print(repr(q),actual,"expected",expected)
        assert actual==expected
    matches("")
    inputs=p.locator('input:visible:not([type]), input[type=text]:visible, input[type=search]:visible, textarea:visible, [contenteditable=true]:visible').or_(p.get_by_role("searchbox")).or_(p.get_by_role("textbox"))
    top=min(button(t).bounding_box()["y"] for t in titles)
    boxes=[box for box in inputs.all() if box.is_editable() and box.bounding_box()["y"]<top]
    print("列表上方可输入框数量",len(boxes))
    assert boxes,"列表上方未找到可输入的搜索框"
    for q in ["周末","骑行","游泳",""]:
        boxes[0].fill(q)
        matches(q)
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version)
        check(p)
