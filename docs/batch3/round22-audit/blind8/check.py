from localui import session,sys,expect
import re

def check(p):
    def button(name):
        return p.get_by_role("button",name=name,exact=True)
    def click(name):
        button(name).click()
    def fill(text):
        p.get_by_role("textbox").fill(text)
    click("说说我的想法")
    fill("带爸妈过周末")
    click("仅讨论")
    click("添加做法")
    fill("去郊外散步")
    click("加入比较")
    click("补材料")
    src=p.get_by_role("textbox",name="材料出处")
    note=p.get_by_role("textbox").last
    s,n="家人群聊","妈妈说想看看晚霞"
    def write():
        src.fill(s)
        note.fill(n)
    write()
    print("初填",src.input_value(),note.input_value())
    def cancel(discard):
        seen=[]
        def answer(d):
            seen.append((d.type,d.message))
            d.accept() if discard else d.dismiss()
        p.on("dialog",answer)
        click("取消")
        p.wait_for_timeout(500)
        p.remove_listener("dialog",answer)
        if seen:
            print("浏览器确认",seen,"放弃",discard)
            return
        print("取消后的界面",p.locator("body").aria_snapshot())
        if not src.is_visible() and button("补材料").is_enabled():
            click("补材料")
            print("重开后",repr(src.input_value()),repr(note.input_value()))
            raise AssertionError("取消后直接关闭，未询问是否放弃")
        pat="放弃|丢弃|舍弃|不保存|确认取消|确定取消|确定离开" if discard else "继续|保留|再想想|不放弃|返回编辑|再写|不丢弃"
        targets=p.get_by_role("button",name=re.compile(pat))
        if discard:
            targets=targets.filter(has_not_text=re.compile("不放弃|不丢弃"))
        assert targets.count()==1,"请独审人工判断页面选项"
        print("选择",targets.aria_snapshot())
        targets.click()
    cancel(False)
    expect(src).to_have_value(s)
    expect(note).to_have_value(n)
    note.fill(n+"，最好傍晚出门")
    cancel(True)
    expect(src).to_be_hidden()
    expect(button("补材料")).to_be_enabled()
    expect(p.get_by_text("支持的出处 0 个，质疑的出处 0 个。",exact=True)).to_be_visible()
    click("补材料")
    expect(src).to_have_value("")
    expect(note).to_have_value("")
    write()
    cancel(False)
    click("保存材料")
    expect(p.get_by_text("支持的出处 1 个，质疑的出处 0 个。",exact=True)).to_be_visible()
    print("继续、放弃、重新填写并保存通过")
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)
