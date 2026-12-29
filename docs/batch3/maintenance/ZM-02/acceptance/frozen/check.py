import sys
from pathlib import Path
from localui import session, expect

kit = Path(sys.argv[1]).resolve()
evidence = Path(sys.argv[2]) if len(sys.argv) == 3 else None
if evidence:
    evidence.mkdir(parents=True, exist_ok=True)
    if any(evidence.iterdir()):
        raise ValueError("请提供空证据目录")

def shot(name):
    p.wait_for_timeout(350)
    if evidence:
        p.screenshot(path=evidence / (name+".png"))

def button(name):
    return p.get_by_role("button", name=name, exact=True)

def require(condition, message):
    if not condition:
        if evidence:
            (evidence / "FAIL.txt").write_text(message+"\n", encoding="utf-8")
        raise AssertionError(message)

with session(kit) as p:
    ideas = ["周末想逛旧书店", "换季要整理衣柜"]
    for title in ideas:
        button("记一件事").click()
        p.get_by_role("textbox", name="你想办成什么？").fill(title)
        button("仅讨论").click()
        expect(p.get_by_role("heading", name=title, exact=True)).to_be_visible()
        button("返回").click()
        expect(p.get_by_role("heading", name="全部想法", exact=True)).to_be_visible()
    for title in ideas:
        expect(p.get_by_text(title, exact=True)).to_be_visible()
    shot("01-ideas")
    button("打开快捷轮盘").click()
    button("成果").click()
    expect(p.get_by_role("heading", name="成果", exact=True)).to_be_visible()
    expect(p.get_by_text("当前没有可查看的成果", exact=True)).to_be_visible()
    shot("02-empty")
    controls = p.get_by_role("button").or_(p.get_by_role("link"))
    choices = [item for item in controls.all() if item.is_visible() and
               "查看全部想法" in "".join(item.inner_text().split())]
    require(bool(choices), "已有两条讨论，成果为空，页面没有可见的「查看全部想法」入口。")
    entry = choices[0]
    expect(entry).to_be_in_viewport()
    entry.click()
    expect(p.get_by_role("heading", name="全部想法", exact=True)).to_be_visible()
    for title in ideas:
        expect(p.get_by_text(title, exact=True)).to_be_visible()
    shot("03-return")
print("PASS")
