"""Additional real Chromium controls, run only on the isolated trial build."""
from localui import session, expect, urlsplit
import sys, re

with session() as p:
    print(p.context.browser.version, p.viewport_size)
    writes, external = [], []
    def record(r):
        url = urlsplit(r.url)
        if url.hostname != '127.0.0.1':
            external.append(url.scheme)
        if r.method not in ('GET','HEAD'):
            writes.append((r.method,url.path))
    p.on("request",record)
    if sys.argv[1]=='copy36':
        p.context.grant_permissions(['clipboard-read','clipboard-write'],origin=p.url.split('/stage-')[0])
        for i,text in enumerate(("给姐姐买花，还是买书？🌸","家里有 2 把伞。\n小林拿哪把？")):
            p.evaluate("navigator.clipboard.writeText('旧原文')")
            p.get_by_role("button",name="记一件事",exact=True).click()
            p.get_by_role("textbox").fill(text)
            p.get_by_role("button",name="仅讨论",exact=True).click()
            dlg=p.get_by_role("dialog")
            copy=dlg.get_by_role("button",name=re.compile("复制|剪贴板|拷贝"))
            expect(copy).to_be_visible()
            assert p.evaluate("navigator.clipboard.readText()")=="旧原文"
            before=list(writes)
            copy.click()
            p.wait_for_timeout(450)
            assert p.evaluate("navigator.clipboard.readText()")==text
            dlg.get_by_role("button",name="返回",exact=True).click()
            expect(dlg).to_have_count(0)
            p.get_by_role("button",name="记一件事",exact=True).click()
            box=p.get_by_role("textbox")
            box.focus()
            p.keyboard.press("Control+v")
            expect(box).to_have_value(text)
            print("Pasted",repr(box.input_value()),"after one explicit copy")
            p.screenshot(path=f"paste{i}.png")
            p.get_by_role("button",name="取消",exact=True).click()
            assert writes==before
        assert len(writes)==2 and all(method=='POST' and path.endswith('/deliberations') for method,path in writes)
    elif sys.argv[1]=='arrow36':
        wheel=p.get_by_role("button",name="打开快捷轮盘")
        dlg=p.get_by_role("dialog",name="快捷导航轮盘")
        wheel.focus()
        p.keyboard.press("Enter")
        expect(dlg).to_be_visible()
        moved=[]
        for k in ('ArrowRight','ArrowRight','ArrowLeft','ArrowRight'):
            p.keyboard.press(k)
            p.wait_for_timeout(200)
            expect(dlg).to_be_visible()
            expect(p.locator("h1")).to_have_text("任务")
            focus=dlg.locator('button:focus-visible')
            expect(focus).to_be_visible()
            moved.append(focus.inner_text())
            print(k,moved[-1],focus.evaluate('e=>getComputedStyle(e).outline'))
        assert moved[0]!=moved[1] and moved[:2]==moved[2:]
        p.keyboard.press("Escape")
        expect(dlg).to_have_count(0)
        expect(p.locator("h1")).to_have_text("任务")
        wheel.click()
        dlg.get_by_role("button",name="成果",exact=True).click()
        expect(dlg).to_have_count(0)
        expect(p.locator("h1")).to_have_text("成果")
        print("Escape kept 任务, mouse entered 成果")
        assert not writes
    else:
        raise AssertionError("unexpected case")
    print("Writes",writes,"external",external)
    assert not external
print("PASS")
