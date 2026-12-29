from localui import session,sys,Path,expect
import re
kit=sys.argv[1] if len(sys.argv)>1 else "../zhan-v9-87f4447/zhan-local"
with session(kit) as p:
    p.context.grant_permissions(["clipboard-read","clipboard-write"],origin=p.url.split("/stage-")[0])
    dlg=p.get_by_role("dialog")
    for i,w in enumerate(["周末去植物园，还是在家读书？","周三下班接小雨，记得带伞。"]):
        p.get_by_role("button",name="记一件事",exact=True).click()
        p.get_by_role("textbox").fill(w)
        p.get_by_role("button",name="仅讨论",exact=True).click()
        expect(dlg.get_by_text(w,exact=True).first).to_be_visible()
        p.evaluate("navigator.clipboard.writeText('上次的内容')")
        def copy_action():
            return dlg.get_by_role("button",name=re.compile("复制|拷贝|剪贴板")).or_(dlg.get_by_title(re.compile("复制|剪贴板"))).first
        print(dlg.aria_snapshot())
        if not copy_action().count():
            dlg.get_by_text(re.compile("^回看最初的愿望")).first.click()
            print(dlg.aria_snapshot())
        p.screenshot(path=f"discussion{i}.png")
        assert copy_action().count(),"讨论中未找到复制入口"
        copy_action().click()
        p.wait_for_timeout(500)
        result=p.evaluate("navigator.clipboard.readText()")
        print("实际剪贴板",repr(result))
        assert result==w
        dlg.get_by_role("button",name="返回",exact=True).click()
        expect(dlg).to_have_count(0)
print("PASS")
