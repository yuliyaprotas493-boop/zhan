"""Supplement only. Real isolated local kit, no user data or model."""
from find import (expect, sync_playwright, connect, serve, Path, json, os, shutil, sys,
                  TemporaryDirectory, urlsplit, sha256)
from urllib.parse import unquote

OPEN = "周末去骑车🙂"
CHOSEN = "周末整理阳台"
PAUSED = "周末修理书架"
GONE = "取消周末茶会"
OTHER = "周一带伞上班"
HIDDEN = "山楂盆栽"
GROUP = {OPEN:"还在考虑", CHOSEN:"有了选择", PAUSED:"暂时放下", GONE:"已撤回", OTHER:"还在考虑"}


def exercise(browser, url, key, width, work):
    p, blocked = connect(browser, url, key, width)
    p.set_default_timeout(4800)
    b = lambda t:p.get_by_role("button",name=t,exact=True)
    go = lambda t:b(t).click()
    def post(action):
        with p.expect_response(lambda r:r.request.method=="POST") as result:
            go(action)
        assert result.value.ok and "/deliberations" in result.value.url
        p.wait_for_timeout(250)

    for title in (GONE,PAUSED,CHOSEN,OPEN,OTHER):
        go("记一件事")
        p.get_by_role("textbox").fill(title)
        post("仅讨论")
        if title==GONE:
            go("撤回讨论")
            post("确认撤回讨论")
        elif title==PAUSED:
            post("暂时放下")
        elif title==CHOSEN:
            go("添加做法")
            p.get_by_placeholder("写一个值得比较的做法").fill(HIDDEN)
            post("加入比较")
            go("考虑这个")
            post("记下这次选择")
        if b("返回").is_visible():
            go("返回")
        expect(b(title)).to_be_visible()
    p.close()
    assert not blocked
    p, blocked = connect(browser, url, key, width)
    writes, leaks = [], []
    def observe(r):
        if r.method not in ["HEAD","GET","OPTIONS"]:
            writes.append((r.method,urlsplit(r.url).path))
        if any(word in unquote(r.url) for word in (HIDDEN,"周末","无人命中")):
            leaks.append(True)
    p.on("request",observe)
    def home():
        expect(p.get_by_text("最近的想法",exact=True)).to_be_visible()
        return [t for t in p.locator("main button:visible").all_inner_texts() if t in GROUP]
    recent=home()
    assert OPEN in recent and OTHER in recent and GONE not in recent, recent
    print("Recent before",recent)
    go("查看全部想法")
    def matches(q):
        p.wait_for_timeout(450)
        actual={}
        group=None
        for node in p.locator('main h2:visible, main button:visible, main [role=heading]:visible').all():
            t=node.inner_text().strip()
            if t in GROUP.values():
                group=t
            if t in GROUP:
                assert t not in actual
                actual[t]=group
        print("query",repr(q),actual)
        assert actual=={t:v for t,v in GROUP.items() if q in t}
        assert HIDDEN not in p.locator("body").inner_text()
        assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    def edit():
        b(OPEN).dblclick()
        field=p.get_by_role("dialog").get_by_role("textbox")
        go("修改想法")
        expect(field).to_have_value(OPEN)
        n=len(OPEN.encode("utf-16-le"))//2
        pos=field.evaluate("e=>[document.activeElement===e,e.selectionStart,e.selectionEnd]")
        print("Focus",pos)
        assert pos==[True,n,n]
        p.keyboard.insert_text("再出发")
        p.keyboard.press("ArrowLeft")
        for s in ("！","🌱"):
            p.keyboard.insert_text(s)
            p.wait_for_timeout(260)
        expect(field).to_have_value(OPEN+"再出！🌱发")
        go("取消")
        go("返回")
    matches("")
    edit()
    matches("")
    boxes=p.locator('input:visible:not([type]), input[type=text]:visible, input[type=search]:visible, textarea:visible, [contenteditable=true]:visible')
    found=[x for x in boxes.all() if x.is_editable() and x.bounding_box()["y"]<b(OPEN).bounding_box()["y"]]
    print("Search controls",len(found))
    assert found, "missing search above the list"
    box=found[0]
    for query in ("周末","整理","修理","茶会",HIDDEN,"无人命中","", "骑车"):
        box.fill(query)
        matches(query)
    edit()
    box.fill("整理")
    matches("整理")
    go("打开快捷轮盘")
    go("任务")
    assert home()==recent
    print("Task home unchanged",recent)
    go("查看全部想法")
    expect(box).to_be_visible()
    box.fill("周末")
    matches("周末")
    (work/"DELIBERATIONS_REVOKED").touch(exist_ok=False)
    p.wait_for_timeout(6500)
    body=p.locator("body").inner_text()
    assert all(t not in body for t in (*GROUP,HIDDEN,key))
    assert not p.locator('input:visible,textarea:visible').evaluate_all("els=>els.some(e=>e.value.includes('周末'))")
    print("Revoked, visible ideas and query gone. Extra writes",writes,"blocked",blocked,"query in URL",leaks)
    assert not (blocked or writes or leaks)
    p.close()


def run(kit, width):
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root=Path(tmp).resolve()
        os.environ["TMPDIR"]=str(root)
        shutil.copytree(kit,root/"zhan-local")
        m=(root/"zhan-local/manifest.json").read_bytes()
        with sync_playwright() as pw,serve(root,sys.executable) as (url,key):
            b=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
            print(json.loads(m)["revision"],sha256(m).hexdigest(),b.version,width)
            try:
                exercise(b,url,key,width,root/"demo/work")
            finally:
                b.close()


if __name__=="__main__":
    assert __debug__
    run(Path(sys.argv[1]),int(sys.argv[2]))
