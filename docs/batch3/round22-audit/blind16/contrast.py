"""Check draft persistence and unintended writes in the original local kit."""
import sys
from localui import session, expect

with session(sys.argv[1]) as p:
    draft = "周六想和同事去露营，还得问问"
    writes, sent = [], []
    def observe(r):
        if r.method != "GET":
            writes.append((r.method, r.url.split("?")[0].split("/")[-1]))
        if draft in r.url or draft in (r.post_data or ""):
            sent.append(r.method)
    p.on("request", observe)
    open_input = p.get_by_role("button", name="说说我的想法")
    box = p.get_by_role("textbox", name="你想办成什么？")
    open_input.click()
    box.fill(draft)
    p.wait_for_timeout(2500)
    print("Before", repr(box.input_value()), "present in session/local storage",
          p.evaluate("s => [sessionStorage, localStorage].map(store => JSON.stringify(store).includes(s))", draft))
    p.reload()
    expect(p.get_by_role("heading", name="任务", exact=True)).to_be_visible()
    p.wait_for_timeout(1500)
    if not box.is_visible():
        open_input.click()
    print("Reopened", repr(box.input_value()))
    p.keyboard.insert_text("大家的时间。") if box.evaluate("b=>b===document.activeElement") else box.press_sequentially("大家的时间。")
    p.wait_for_timeout(600)
    print("Edited", repr(box.input_value()), "non-GET", writes, "literal sent", sent)
