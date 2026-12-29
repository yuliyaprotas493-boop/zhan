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
    button("菜单与对话").click()
    button("成员名册").click()
    drawer = p.get_by_role("complementary", name="工具抽屉")
    roster = drawer.get_by_role("region", name="成员与职责")
    expect(roster).to_be_visible()
    for name in ["总架构师", "中书一席（中书省一席）", "兵部一席", "文件核验员 3"]:
        expect(button(name)).to_be_visible()
    names = []
    for group in ["常设席位", "常驻 BOT", "本地执行成员"]:
        rows = roster.get_by_role("region", name=group).get_by_role("button")
        names.extend(row.inner_text().splitlines()[0].strip() for row in rows.all())
    shot("01-roster")
    fields = drawer.get_by_role("searchbox").or_(drawer.get_by_role("textbox"))
    inputs = [item for item in fields.all() if item.is_visible() and item.is_editable()]
    require(bool(inputs), "成员名册已加载，名册内没有可以输入姓名的框。")
    field = inputs[0]
    expect(field).to_be_in_viewport()

    def filter_names(keyword, picture):
        field.fill(keyword)
        p.wait_for_timeout(550)
        for name in names:
            row = drawer.get_by_role("button", name=name, exact=True)
            if keyword in name:
                expect(row).to_be_visible()
            else:
                expect(row).to_have_count(0)
        shot(picture)

    filter_names("一席", "02-matches")
    filter_names("核验员", "03-numbered")
    filter_names("", "04-reset")
    filter_names("核验员", "05-refilter")
    button("文件核验员 3").click()
    profile = drawer.get_by_role("region", name="成员档案")
    expect(profile.get_by_role("heading", name="文件核验员 3", exact=True)).to_be_visible()
    shot("06-profile")
print("PASS")
