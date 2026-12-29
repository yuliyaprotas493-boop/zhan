"""Additional real UI check when the host already refuses resource admission."""
from status import *
import json

def exercise(browser,url,key,width,work):
    p,blocked=connect(browser,url,key,width)
    b=lambda t:p.get_by_role("button",name=t,exact=True)
    writes=[]
    listen=lambda p:p.on("request",lambda r:writes.append((r.method,urlsplit(r.url).path)) if r.method!="GET" else None)
    listen(p)
    def tap(t):
        target=b(t)
        expect(target).to_be_visible()
        target.scroll_into_view_if_needed()
        box=target.bounding_box()
        assert box["x"]>=-1 and box["x"]+box["width"]<=width+1
        target.tap() if width<800 else target.click()
    print("Chromium",browser.version,width)
    for n in range(2):
        tap("菜单与对话")
        expect(p.get_by_label("工具抽屉")).to_be_visible()
        p.keyboard.press("Escape")
        expect(b("菜单与对话")).to_be_focused()
        p.keyboard.press("Enter")
        expect(p.get_by_label("工具抽屉")).to_be_visible()
        p.keyboard.press("Escape")
        expect(b("菜单与对话")).to_be_focused()
    print("Esc returns to launcher and Enter reopens twice")
    for t in ("查看文件核对选项","核对交接资料","开始办理"):
        tap(t)
    label="有结果不明的步骤，需核对"
    for phase in ("initial","reconnected"):
        expect(p.get_by_text(label,exact=True)).to_be_visible(timeout=15000)
        assert "%" not in p.get_by_role("main").inner_text()
        tap("查看办理进度")
        panel=p.get_by_role("dialog")
        expect(panel.get_by_text(label,exact=True)).to_be_visible()
        expect(panel).to_contain_text("已核对材料 0/3 份")
        assert all(not any(v in name for v in ("签收","下载")) for name in panel.get_by_role("button").all_inner_texts())
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        print(phase,panel.aria_snapshot())
        assert not blocked
        p.close()
        if phase=="initial":
            p,blocked=connect(browser,url,key,width)
            listen(p)
    print("Writes",writes)
    assert writes==[("POST","/api/stage-e/intent-preview"),("POST","/api/stage-e/goals")]
    goal,=list((work/"goals").glob("g-*"))
    meta=json.loads((goal/"meta.json").read_bytes())
    print("Persisted",meta["status"],"acceptance",(goal/"acceptance.json").exists())
    assert meta["status"]=="needs_reconcile" and not (goal/"acceptance.json").exists()

if __name__=="__main__":
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp:
        root=Path(tmp).resolve()
        os.environ["TMPDIR"]=str(root)
        shutil.copytree(sys.argv[1],root/"zhan-local")
        with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
            exercise(browser,url,key,int(sys.argv[2]),root/"demo/work")
            browser.close()
