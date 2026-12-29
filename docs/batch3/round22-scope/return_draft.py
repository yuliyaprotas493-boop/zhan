"""Check the same open window after another window consumes the last objective."""
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from check import button, connect, snapshot, trial


def exercise(browser, kit, costs):
    posts = []
    with trial(kit, costs) as (url, key):
        a = connect(browser, url, key, "A", posts)
        b = connect(browser, url, key, "B", posts)
        draft = "  帮我比较这批报价\n先看一年的费用。  " if costs else "  帮我找出重复文件\n想留着对照。  "
        button(a, "记一件事").click()
        box = a.get_by_role("textbox")
        box.fill(draft)
        print("窗口 A 草稿", repr(box.input_value()))
        objectives = ["按预算比较方案总成本"] if costs else ["找重复文件", "留一份校验清单"]
        for title in objectives:
            button(b, "记一件事").click()
            button(b, title).click()
            button(b, "开始办理").click()
            expect(button(b, "记一件事")).to_be_visible(timeout=20000)
        assert posts.count(("B", "goals", 200)) == len(objectives)
        back = button(a, "返回全部任务")
        expect(back).to_be_visible(timeout=15000)
        assert box.input_value() == draft
        snapshot(a, "最后一项已用")
        back.click()
        expect(a.get_by_role("heading", name="任务", exact=True)).to_be_visible()
        button(a, "记一件事").click()
        expect(box).to_be_visible()
        after = box.input_value()
        print("窗口 A 返回全部任务再重开", repr(after))
        print("POST", posts)
        passed = after == draft and not any(w == "A" for w, _, _ in posts)
        print("PASS" if passed else "FAIL", "保留原文且无额外办理或讨论")
        a.context.close()
        b.context.close()
        return passed


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
                                     args=["--disable-background-networking"])
        print("Chromium", browser.version)
        results = [exercise(browser, Path(sys.argv[1]).resolve(), cost) for cost in (False, True)]
        browser.close()
    sys.exit(int(not all(results)))
