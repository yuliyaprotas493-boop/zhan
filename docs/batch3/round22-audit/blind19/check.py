from localui import session, expect
from pathlib import Path
import sys,tempfile

def test(p, folder):
    def snap(name):
        p.screenshot(path=folder/(name+".png"))
    def button(name):
        return p.get_by_role("button",name=name,exact=True)
    p.get_by_label("菜单与对话").click()
    button("成员名册").click()
    top=button("查看本项目执行成员 ↓")
    top.click()
    p.wait_for_timeout(850)
    expect(top).not_to_be_in_viewport()
    expect(button("文件核验员 2")).to_be_in_viewport()
    snap("bottom")
    import re
    choices=p.get_by_role("button",name=re.compile("顶|开头|常设|回到最上|回到开|向上|↑|起始|回到上方")).all()+p.get_by_text(re.compile("^(回到|返回|跳到|查看).*(顶部|开头|常设)")).all()
    for choice in choices:
        if not choice.is_visible(): continue
        try: expect(choice).to_be_in_viewport(timeout=200)
        except AssertionError: continue
        choice.click()
        break
    else: raise AssertionError("执行成员处未找到回到名册开头的操作")
    p.wait_for_timeout(800)
    snap("returned")
    expect(top).to_be_in_viewport()
    expect(button("个人决策大脑")).to_be_in_viewport()

if __name__=="__main__":
    folder=Path(sys.argv[2]) if len(sys.argv)>2 else Path(tempfile.mkdtemp())
    folder.mkdir(exist_ok=True)
    assert not any(folder.iterdir())
    with session(sys.argv[1] if len(sys.argv)>1 else "zhan-local") as page:
        try:
            test(page,folder)
        except AssertionError as error:
            print("FAIL",error)
            sys.exit(1)
    print("PASS")
