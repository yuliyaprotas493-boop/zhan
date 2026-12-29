"""Compare keyboard selection and direct navigation on original kit."""
import sys
from localui import session, expect

with session(sys.argv[1]) as p:
    p.get_by_role("button", name="打开快捷轮盘").focus()
    dlg = p.get_by_role("dialog", name="快捷导航轮盘")
    for key in ("Enter", "ArrowRight", "ArrowRight", "ArrowLeft", "ArrowRight", "Enter"):
        p.keyboard.press(key)
        p.wait_for_timeout(300)
        print(key, "wheel", dlg.is_visible(), "background", p.locator("h1").all_text_contents(),
              "focused", p.evaluate("document.activeElement.tagName"),
              "highlight", dlg.locator(".is-current").all_inner_texts())
    if not dlg.is_visible():
        p.get_by_role("button", name="打开快捷轮盘").click()
    dlg.get_by_role("button", name="成果", exact=True).click()
    expect(dlg).to_have_count(0)
    print("Clicked 成果, arrived at", p.locator("h1").all_text_contents())
