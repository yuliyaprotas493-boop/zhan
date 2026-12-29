"""Local pending-review rehearsal with no signing authority attached."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from find import TemporaryDirectory,connect,serve,sync_playwright,expect,os,shutil,urlsplit

def check(browser,url,key,width,work):
    p,blocked=connect(browser,url,key,width)
    writes=[]
    p.on("request",lambda r:writes.append((r.method,urlsplit(r.url).path)) if r.method!="GET" else None)
    b=lambda t:p.get_by_role("button",name=t,exact=True)
    def go(t):
        target=b(t)
        expect(target).to_be_visible()
        target.scroll_into_view_if_needed()
        box=target.bounding_box()
        assert box["x"]>=-1 and box["x"]+box["width"]<=width+1
        if width<800:target.tap()
        else:target.click()
    print(width,browser.version)
    for _ in range(2):
        b("菜单与对话").focus()
        p.keyboard.press("Enter")
        drawer=p.get_by_label("工具抽屉")
        expect(drawer).to_be_visible()
        p.keyboard.press("Escape")
        expect(drawer).not_to_be_visible()
        expect(b("菜单与对话")).to_be_focused()
        p.wait_for_timeout(400)
        expect(b("菜单与对话")).to_be_focused()
    print("Menu focus restored twice")
    go("查看文件核对选项")
    go("核对交接资料")
    go("开始办理")
    expect(p.get_by_text("交付进度 40%",exact=True)).to_be_visible(timeout=18000)
    p.wait_for_timeout(600)
    print(p.get_by_role("status").filter(has_text="交付进度").inner_text())
    go("查看办理进度")
    panel=p.get_by_role("dialog",name="详情")
    expect(panel.get_by_text("等待独立审核",exact=True)).to_be_visible()
    print("First frame",panel.inner_text())
    expect(panel).to_contain_text("待独审材料 3 份")
    expect(panel).to_contain_text("不能交付")
    assert "待独审材料 3 份" in " ".join(panel.inner_text().split()) and "不能交付" in panel.inner_text()
    assert not any("签收" in x or "下载" in x for x in panel.get_by_role("button").all_inner_texts())
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
    print(panel.aria_snapshot())
    print("Pending, no acceptance, writes",writes)
    assert writes==[("POST","/api/stage-e/intent-preview"),("POST","/api/stage-e/goals")]
    assert not blocked and len(list((work/"goals").glob("g-*")))==1
    assert not list(work.glob("goals/*/acceptance.json"))
    p.keyboard.press("Escape")
    expect(panel).not_to_be_visible()
    assert not blocked
    p.close()
    p,blocked=connect(browser,url,key,width)
    expect(p.get_by_text("交付进度 40%",exact=True)).to_be_visible()
    go("查看办理进度")
    expect(p.get_by_text("等待独立审核",exact=True)).to_be_visible()
    assert not blocked
    print("Still pending after reconnect")
    p.close()

if __name__=="__main__":
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp:
        root=Path(tmp).resolve()
        os.environ["TMPDIR"]=str(root)
        shutil.copytree(sys.argv[1],root/"zhan-local")
        with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
            check(browser,url,key,int(sys.argv[2]),root/"demo/work")
            browser.close()
