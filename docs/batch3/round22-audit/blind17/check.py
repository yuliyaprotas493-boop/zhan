from localui import session,sys,Path,expect
kit=sys.argv[1] if len(sys.argv)>1 else "../zhan-v9-87f4447/zhan-local"
with session(kit) as p:
    wheel=p.get_by_role("button",name="打开快捷轮盘")
    wheel.focus()
    p.keyboard.press("Enter")
    dlg=p.get_by_role("dialog",name="快捷导航轮盘")
    expect(dlg).to_be_visible()
    print(dlg.aria_snapshot())
    def current():
        return p.evaluate("""() => {
            const a=document.activeElement;
            const selected=document.getElementById(a.getAttribute('aria-activedescendant'));
            return (selected||a).innerText.trim()
        }""")
    def press(k):
        p.keyboard.press(k)
        p.wait_for_timeout(250)
        expect(dlg).to_be_visible()
        print("背景标题",p.locator("h1").all_text_contents())
        p.screenshot(path=f"{len(keys)}.png")
        keys.append(current())
        print(k,repr(keys[-1]))
    keys=[]
    print("打开后",repr(current()))
    for key in ["ArrowRight","ArrowRight","ArrowLeft","ArrowRight"]:press(key)
    choices=[b.inner_text().strip() for b in dlg.get_by_role("button").all()]
    assert all(x in choices for x in keys) and keys[0]!=keys[1] and keys[:2]==keys[2:],"左右没有来回选中轮盘项目"
    if keys[-1]=="任务":press("ArrowRight")
    dest=keys[-1]
    assert dest in choices and dest!="任务"
    p.keyboard.press("Enter")
    expect(dlg).to_have_count(0)
    actual=p.get_by_role("heading",level=1).inner_text()
    print("选择",dest,"进入",actual)
    assert actual==dest or (dest=="裁决" and actual=="全部想法")
print("PASS")
