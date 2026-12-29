from localui import session, expect
from pathlib import Path
import sys,tempfile

def test(p, folder):
    def snap(name):
        p.screenshot(path=folder/(name+".png"))
    def button(name):
        return p.get_by_role("button",name=name,exact=True)
    button("说说我的想法").click()
    box=p.get_by_role("textbox",name="你想办成什么？")
    base="周末安排"*256
    tail="再想一下吧"
    box.fill(base+tail)
    label=p.get_by_text("超出 5 字",exact=True)
    expect(label).to_be_visible()
    snap("before")
    label.click()
    p.wait_for_timeout(350)
    snap("after")
    expect(box).to_have_value(base+tail)
    bounds=box.evaluate("e=>[e.selectionStart,e.selectionEnd]")
    assert bounds==[1024,1029], f"实际选区 {bounds}，预期 [1024, 1029]"
    p.keyboard.insert_text("好")
    expect(box).to_have_value(base+"好")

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
