"""Test the literal advisory and contrast with real numbered operators. No model invocation."""
from pathlib import Path
import json
import sys
from frozen.localui import session, expect

kit = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2])
assert not out.exists()
log = []
with session(kit) as page:
    def button(title):
        return page.get_by_role("button", name=title, exact=True)

    button("菜单与对话").click()
    with page.expect_response("**/api/stage-e/directory") as event:
        button("成员名册").click()
    data = event.value.json()
    names = [p["name"] for k in ("seats", "bots", "operators") for p in data[k]]
    assert len(names) == 26 and len(set(names)) == 26
    field = page.get_by_role("searchbox")
    for q in ("张", "李", "核验员"):
        field.fill(q)
        page.wait_for_timeout(300)
        visible = [n for n in names if button(n).is_visible()]
        assert visible == [n for n in names if q in n]
        if not visible:
            expect(page.get_by_text("没有匹配的成员，换几个字试试。")).to_be_visible()
        log.append(dict(term=q, visible=visible))
    expected = {p["name"]: p["id"] for p in data["operators"] if p["name"] in visible}
    assert len(expected) == len(set(expected.values())) == 4
    for n, identity in expected.items():
        with page.expect_response("**/api/stage-e/members/*") as event:
            button(n).click()
        response = event.value
        assert response.status == 200 and response.json()["id"] == identity
        expect(page.get_by_role("heading", name=n, exact=True)).to_be_visible()
        with page.expect_response("**/api/stage-e/directory"):
            button("返回成员名册").click()
        expect(field).to_have_value("核验员")
        log.append(dict(profile=n, sameId=True))
print(log)
out.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n")
