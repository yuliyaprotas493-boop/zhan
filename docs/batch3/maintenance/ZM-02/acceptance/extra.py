"""Independent affordance, navigation and list checks with different note titles."""
from pathlib import Path
import json
import sys

from playwright.sync_api import expect
from replay import session

TITLES = ["雨天想看木版画", "该去修蓝色雨伞了"]
ENTRY = "查看全部想法"


def exercise(page, out, width, result):
    mobile = width < 800
    errors = []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("dialog", lambda d: errors.append(d.type))

    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    def heading(label):
        expect(page.get_by_role("heading", name=label, exact=True)).to_be_visible()

    def press(control):
        if mobile:
            control.tap()
        else:
            control.click()

    def shot(name):
        page.wait_for_timeout(350)
        assert not errors, errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=out / f"{width}-{name}.png", animations="disabled")

    def all_ideas():
        heading("全部想法")
        for title in TITLES:
            expect(page.get_by_text(title, exact=True)).to_be_visible()

    def results():
        press(button("打开快捷轮盘"))
        press(button("成果"))
        heading("成果")
        expect(page.get_by_text("当前没有可查看的成果", exact=True)).to_be_visible()
        expect(button("回到任务")).to_be_visible()

    for title in TITLES:
        press(button("记一件事"))
        page.get_by_role("textbox", name="你想办成什么？").fill(title)
        with page.expect_response(lambda r: r.request.method == "POST"
                                  and r.url.endswith("/deliberations")) as saved:
            press(button("仅讨论"))
        row = saved.value.json()
        assert saved.value.status == 200 and row["original"] == title and row["actionAllowed"] is False
        heading(title)
        press(button("返回"))
        heading("全部想法")
    all_ideas()
    result["saved"] = TITLES

    # Precondition: leave the ideas page with exactly one match.
    search = page.get_by_role("searchbox", name="搜索想法标题或已选做法")
    search.fill("木版画")
    expect(page.get_by_text(TITLES[0], exact=True)).to_be_visible()
    expect(page.get_by_text(TITLES[1], exact=True)).not_to_be_visible()
    shot("filter")
    result["filter"] = search.input_value()
    results()
    shot("empty")
    result["empty"] = True

    entry = button(ENTRY).or_(page.get_by_role("link", name=ENTRY, exact=True))
    result["entries"] = entry.count()
    if result["entries"]:
        expect(entry).to_have_count(1)
        assert "".join(entry.inner_text().split()) == ENTRY
        expect(entry).to_be_enabled()
        expect(entry).to_be_in_viewport(ratio=1)
        result["bounds"] = entry.bounding_box()
        assert entry.evaluate("""el => {
            const b=el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(b.x+b.width/2, b.y+b.height/2))
        }""")
        if mobile:
            entry.tap()
        else:
            for _ in range(14):
                if entry.evaluate("el => el === document.activeElement"):
                    break
                page.keyboard.press("Tab")
            expect(entry).to_be_focused()
            page.keyboard.press("Enter")
        all_ideas()
        expect(search).to_have_value("")
        shot("all")
        result["unfiltered"] = True
        for title in TITLES:
            # Existing discussion rows expand on single activation. Only the
            # results-to-list entry above is a one-tap navigation control.
            row = page.get_by_text(title, exact=True)
            if mobile:
                bounds = row.bounding_box()
                x = bounds["x"] + bounds["width"] / 2
                y = bounds["y"] + bounds["height"] / 2
                taps = row.evaluate_handle("""el => {
                    const times = []
                    el.addEventListener('click', e => {
                        if (e.isTrusted) times.push(performance.now())
                    }, {passive:true})
                    return times
                }""")
                page.touchscreen.tap(x, y)
                page.touchscreen.tap(x, y)
                times = taps.json_value()
                assert len(times) == 2, times
                gap = round(times[1]-times[0], 1)
                print(width, title, "touch interval (ms)", gap, flush=True)
                result.setdefault("discussionTapGapsMs", []).append(gap)
            else:
                row.dblclick()
            heading(title)
            press(button("返回"))
            all_ideas()
        result["openedBoth"] = True
        results()

    press(button("回到任务"))
    expect(page.get_by_text("任务", exact=True).first).to_be_visible()
    expect(page.get_by_text("当前没有可查看的成果", exact=True)).not_to_be_visible()
    assert not errors, errors
    result["backToTasks"] = True


def main():
    kit, out = (Path(s).resolve() for s in sys.argv[1:])
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("请提供空证据目录")
    missing = []
    for width, height in [(320, 568), (390, 844), (1280, 844)]:
        result = dict(width=width, height=height, interaction="touch" if width < 800 else "keyboard")
        with session(kit, width, height) as page:
            exercise(page, out, width, result)
        if not result["entries"]:
            missing.append(width)
        (out / f"{width}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n",
                                          encoding="utf-8")
    if missing:
        sys.exit(f"未找到「{ENTRY}」入口，视口宽度 {missing}")
    print("PASS")


if __name__ == "__main__":
    main()
