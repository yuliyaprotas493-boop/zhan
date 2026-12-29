from localui import session, expect
from pathlib import Path
import sys,tempfile

def test(p, folder):
    def snap(name):
        p.screenshot(path=folder/(name+".png"))
    def button(name):
        return p.get_by_role("button",name=name,exact=True)
    p.get_by_role("heading",name="任务",exact=True).click()
    p.keyboard.press("/")
    p.wait_for_timeout(400)
    p.keyboard.insert_text("周末")
    search=p.get_by_role("searchbox",name="搜索工作台")
    snap("after")
    assert search.is_visible(), "按 / 后没有出现工作台搜索框"
    expect(search).to_have_value("周末")
    p.keyboard.press("/")
    expect(search).to_have_value("周末/")
    snap("typed")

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
