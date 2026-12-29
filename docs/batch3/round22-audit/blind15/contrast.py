"""Original kit only. Check both discussions and the clipboard independently."""
import sys
from localui import expect, session

with session(sys.argv[1]) as p:
    p.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=p.url.split("/stage-")[0])
    writes = []
    p.on("request", lambda r: writes.append(r.url.split("?")[0].split("/")[-1]) if r.method == "POST" else None)
    for wish in ("周末去植物园，还是在家读书？", "周三下班接小雨，记得带伞。"):
        p.get_by_role("button", name="记一件事", exact=True).click()
        p.get_by_role("textbox").fill(wish)
        p.get_by_role("button", name="仅讨论", exact=True).click()
        dlg = p.get_by_role("dialog")
        title = dlg.get_by_role("heading", name=wish, exact=True)
        expect(title).to_be_visible()
        p.evaluate("navigator.clipboard.writeText('上次的内容')")
        title.click()
        dlg.locator("summary").first.click()
        p.wait_for_timeout(450)
        print(wish, dlg.get_by_role("button").all_inner_texts())
        print("Clipboard after title and history clicks:", p.evaluate("navigator.clipboard.readText()"))
        dlg.get_by_role("button", name="返回", exact=True).click()
        expect(dlg).to_have_count(0)
    print("Both returned. POST endpoints:", writes)
