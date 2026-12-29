"""Additional browser checks for a standalone change on e2aab1b. No edit feature required."""
from find import (connect, serve, sync_playwright, Path, TemporaryDirectory, expect,
                  click, shutil, sha256, os, sys, urlsplit)
from urllib.parse import unquote


def check(browser, url, key, width, work):
    p, blocked = connect(browser,url,key,width)
    private = "花园里的石榴"
    titles = ["周末出门","周末骑车","周末下棋","周末散步","周二采购"]
    b = lambda text:p.get_by_role("button",name=text,exact=True)
    def save(action):
        with p.expect_response(lambda r:r.request.method=="POST") as resp:
            click(p,action)
        assert resp.value.ok and "/deliberations" in resp.value.url
        expect(b("返回")).to_be_enabled()
    for i,title in enumerate(titles):
        click(p,"记一件事")
        p.get_by_role("textbox").fill(title)
        save("仅讨论")
        if i==0:
            click(p,"撤回讨论")
            save("确认撤回讨论")
        elif i==1:
            save("暂时放下")
        elif i==2:
            click(p,"添加做法")
            p.get_by_placeholder("写一个值得比较的做法").fill(private)
            save("加入比较")
            click(p,"考虑这个")
            save("记下这次选择")
        click(p,"返回")
        expect(b(title)).to_be_visible()
    assert not blocked
    p.close()
    p, blocked = connect(browser,url,key,width)
    requests = []
    p.on("request",lambda r:requests.append((r.method,unquote(r.url))))
    def recent():
        expect(b("查看全部想法")).to_be_visible()
        return [v for v in p.locator("main button:visible").all_inner_texts() if v in titles]
    first = recent()
    assert set(first)==set(titles[2:])
    click(p,"查看全部想法")
    expect(b(titles[0])).to_be_visible()
    field=p.get_by_role("searchbox").or_(p.get_by_role("textbox"))
    expect(field).to_have_count(1)
    for q in ("周末","出门","骑车","下棋",private,"无人命中","","散步"):
        field.fill(q)
        p.wait_for_timeout(600)
        actual=[t for t in titles if b(t).is_visible()]
        print(repr(q),actual)
        assert actual==[t for t in titles if q in t]
        assert private not in p.locator("body").inner_text()
    click(p,"打开快捷轮盘")
    click(p,"任务")
    assert recent()==first
    assert not blocked and all(m=="GET" and private not in u and "周末" not in u for m,u in requests)
    print("Home unchanged",first,"no writes, no query in URL")
    click(p,"查看全部想法")
    field.fill("周末")
    expect(b(titles[2])).to_be_visible()
    (work/"DELIBERATIONS_REVOKED").touch(exist_ok=False)
    p.wait_for_timeout(6500)
    print("Visible before reconnect after revocation",[t for t in titles if b(t).is_visible()])
    # e2aab1b updates grants on reconnect. Force a real refresh of the grant here.
    p.close()
    p, blocked = connect(browser,url,key,width)
    click(p,"打开快捷轮盘")
    click(p,"裁决")
    p.wait_for_timeout(900)
    assert not any(s in p.locator("body").inner_text() for s in titles+[private])
    assert not blocked
    print("Revoked reconnect: no discussion content")
    p.close()


if __name__=="__main__":
    assert __debug__
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as folder:
        root=Path(folder).resolve()
        os.environ["TMPDIR"]=str(root)
        shutil.copytree(sys.argv[1],root/"zhan-local")
        with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
            width=int(sys.argv[2])
            print("Chromium",browser.version,"viewport",width,844)
            check(browser,url,key,width,root/"demo/work")
            browser.close()
