"""Hold-out 4. Real browser on an isolated kit; no inference or approvals."""
import re
import sys
from pathlib import Path
import find


def exercise(browser, url, key, width):
    page, blocked = find.connect(browser, url, key, width)
    find.click(page, "说说我的想法")
    page.locator("textarea:visible").fill("周末带外婆到哪里晒太阳？")
    find.click(page, "仅讨论")
    first, second = "去楼下花园", "去河边公园"
    def save(expected):
        with page.expect_response(lambda response: response.request.method == "POST"
                                  and response.url.endswith("/events")) as response:
            find.click(page, "加入比较")
        assert response.value.status == 200 and response.value.json()["options"] == expected
        find.expect(page.locator("textarea:visible")).to_have_count(0)
        print("Saved", expected)
    find.click(page, "添加做法")
    box = page.get_by_placeholder("写一个值得比较的做法")
    box.fill(first)
    save([first])
    writes = []
    page.on("request", lambda req: writes.append(req.method) if req.method == "POST" else None)
    find.click(page, "添加做法")
    issues = []
    for line, duplicate in [("", False), (first, True), ("  " + first + " ", True), ("", False), (second, False)]:
        box.fill(line)
        find.expect(box).to_have_value(line)
        page.wait_for_timeout(450)
        editor = box.locator("xpath=ancestor::form[1]").inner_text()
        hint = bool(re.search("重复|已.{0,8}(有|在|存在|过|加|列|保存)|提过|相同|一样|加过", editor))
        print(repr(line), editor.splitlines(), "hint", hint)
        if hint != duplicate:
            issues.append(line)
        if duplicate:
            find.expect(page.get_by_role("button", name="加入比较", exact=True)).to_be_disabled()
    assert not writes
    save([first, second])
    assert writes == ["POST"] and not blocked
    page.close()
    assert not issues, ("Inspect hint against frozen criteria", issues)


if __name__ == "__main__" and __debug__:
    find.check = exercise
    find.run(Path(sys.argv[1]), int(sys.argv[2]))
