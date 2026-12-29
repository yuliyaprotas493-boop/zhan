from pathlib import Path
import sys,re
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"blind13"))
from localui import session,expect,urlsplit
with session(sys.argv[1]) as p:
    p.set_viewport_size({"width":320,"height":690})
    p.set_default_timeout(5000)
    b=lambda s:p.get_by_role("button",name=s,exact=True)
    tap=lambda s:b(s).tap()
    t=lambda s:p.get_by_role("textbox").fill(s)
    main=p.get_by_role("main");d=p.get_by_role("dialog")
    term="植物园";title="周末出行"
    search=p.get_by_role("searchbox")
    writes=[]
    p.on("request",lambda r:writes.append((r.method,urlsplit(r.url).path)) if r.method!="GET" else None)
    def inspect(name):
        p.wait_for_timeout(500)
        print(name,p.locator("body").aria_snapshot()[:430])
        p.screenshot(path=name+".png")
    def back():
        tap("返回")
        expect(search).to_be_visible()
        p.wait_for_timeout(500)
    def reopen():
        main.get_by_text(title,exact=False).first.dblclick()
        expect(d).to_contain_text(term)
    def probe(hidden):
        old=len(writes)
        for q,match in [(term,not hidden),("坐轮船",False),(title,True)]:
            search.fill(q)
            p.wait_for_timeout(700)
            body=main.inner_text()
            print("search",q,repr(body))
            assert (title in body)==match
            if hidden:assert term not in main.aria_snapshot()
        search.fill("")
        assert len(writes)==old
    tap("说说我的想法");t(title);tap("仅讨论")
    for option in ("坐轮船",term):
        tap("添加做法");t(option);tap("加入比较")
        expect(b("考虑这个").nth(1 if option==term else 0)).to_be_visible()
    b("考虑这个").nth(1).tap();tap("记下这次选择")
    expect(b("记录实际结果")).to_be_visible()
    back();inspect("shown");probe(False)
    reopen();tap("隐藏列表预览");inspect("toggle")
    back();inspect("hidden");probe(True)
    reopen();tap("暂时放下");inspect("pause-detail")
    if b("返回").is_visible():back()
    inspect("paused");probe(True)
    reopen();print("paused detail",d.aria_snapshot()[-340:])
    print(writes)
