"""Exercise Chromium composition, keyboard editing and group state on a fresh trial."""
import json
from pathlib import Path
import re
import sys

from frozen.localui import expect, session

kit = Path(sys.argv[1]).resolve()
outfile = Path(sys.argv[2])
assert not outfile.exists()
events = []
with session(kit) as p:
    def button(name):
        return p.get_by_role("button", name=name, exact=True)

    button("菜单与对话").click()
    button("成员名册").click()
    box = p.get_by_role("searchbox")
    member = button("兵部一席")
    expect(member).to_be_visible()
    toggle = p.get_by_role("button", name=re.compile("^常驻 BOT"))
    toggle.click()
    expect(member).to_be_hidden()
    box.focus()
    cdp = p.context.new_cdp_session(p)
    cdp.send("Input.imeSetComposition", dict(text="yixi", selectionStart=4, selectionEnd=4))
    expect(box).to_have_value("yixi")
    expect(button("个人决策大脑")).to_be_visible()
    events.append(["composition", box.input_value(), "original seats retained"])
    cdp.send("Input.insertText", dict(text="一席"))
    expect(member).to_be_visible()
    expect(button("兵部二席")).to_have_count(0)
    events.append(["committed", box.input_value(), toggle.inner_text()])
    p.keyboard.press("Control+a")
    p.keyboard.press("Backspace")
    expect(box).to_have_value("")
    expect(member).to_be_hidden()
    expect(button("个人决策大脑")).to_be_visible()
    events.append(["cleared", box.input_value(), toggle.inner_text()])
    toggle.click()
    expect(member).to_be_visible()
    box.fill("   总  ")
    expect(p.get_by_text("找到 6 条匹配记录")).to_be_visible()
    events.append(["whitespace", box.input_value(), 6])
    box.fill("核验员")
    expect(button("文件核验员 3")).to_be_visible()
    button("刷新名册").click()
    p.wait_for_timeout(450)
    expect(box).to_have_value("核验员")
    expect(button("文件核验员 3")).to_be_visible()
    expect(member).to_have_count(0)
    events.append(["refresh", box.input_value()])
    button("返回工作台菜单").click()
    button("成员名册").click()
    expect(p.get_by_role("searchbox")).to_have_value("")
    expect(member).to_be_visible()
    events.append(["reopened", box.input_value(), toggle.inner_text()])
print(events)
outfile.write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n")
