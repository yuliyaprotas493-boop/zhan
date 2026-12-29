"""Repeat the same route twice with zero matches, then one expanded match."""
from pathlib import Path
import json
import sys

from playwright.sync_api import expect
from replay import session

TITLES = ["下雨就去逛博物馆", "周末想种点薄荷"]
ENTRY = "查看全部想法"


def revisit(page, width, output):
    def press(item):
        item.tap() if width == 320 else item.click()

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def heading(name):
        expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()

    def shot(label):
        page.screenshot(path=output / f"{width}-{label}.png", animations="disabled")

    def wheel():
        press(button("打开快捷轮盘"))
        press(button("成果"))
        heading("成果")
        expect(page.get_by_text("当前没有可查看的成果", exact=True)).to_be_visible()

    errors = []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    for title in TITLES:
        press(button("记一件事"))
        page.get_by_role("textbox", name="你想办成什么？").fill(title)
        press(button("仅讨论"))
        heading(title)
        press(button("返回"))
        heading("全部想法")

    main = page.get_by_role("main")
    search = main.get_by_role("searchbox")
    rows = main.locator(".wish-row")
    expect(rows).to_have_count(2)
    records = []
    for i, term in enumerate(["没有这样的主题", "薄荷"]):
        search.fill(term)
        expect(rows).to_have_count(i)
        if i == 0:
            expect(main.get_by_role("status")).to_contain_text("没有匹配的想法")
        else:
            press(button(TITLES[1]))
            expect(rows).to_have_attribute("aria-expanded", "true")
        expect(search).to_have_value(term)
        old = search.element_handle()
        shot(f"{i}-before")
        wheel()
        expect(search).to_have_count(0)
        assert old.evaluate("e=>!e.isConnected")
        entry = button(ENTRY)
        expect(entry).to_be_in_viewport(ratio=1)
        if width != 320:
            for _ in range(14):
                if entry.evaluate("e=>e===document.activeElement"):
                    break
                page.keyboard.press("Tab")
            expect(entry).to_be_focused()
        # Observe real clicks and each change to the visible list. No application
        # state is injected. Observe frames as well as DOM mutation batches.
        probe = page.evaluate_handle("""() => {
            const clicks = [], samples = [];
            let frames = 0, frame;
            function click(e) {
                if (e.isTrusted) clicks.push({label:e.target.closest('button')?.innerText,
                    detail:e.detail, pointer:e.pointerType || ''});
            }
            function read() {
                const field = document.querySelector('main input[type=search]');
                if (!field) return;
                const state = {filter:field.value, expanded:document.querySelectorAll(
                    'main .wish-row[aria-expanded=true]').length,
                    titles:[...document.querySelectorAll('main .wish-row')].map(e=>e.innerText)};
                if (JSON.stringify(state)!==JSON.stringify(samples.at(-1))) samples.push(state);
            }
            function tick() {frames++; read(); frame=requestAnimationFrame(tick)}
            const observer=new MutationObserver(read);
            observer.observe(document.body,{attributes:true,childList:true,subtree:true,characterData:true});
            document.addEventListener('click',click,true);
            tick();
            return () => {cancelAnimationFrame(frame); observer.disconnect();
                document.removeEventListener('click',click,true); read();
                return {clicks, samples, frames};};
        }""")
        if width == 320:
            entry.tap()
        else:
            page.keyboard.press("Enter")
        heading("全部想法")
        expect(search).to_have_value("")
        expect(rows).to_have_count(2)
        for title in TITLES:
            expect(button(title)).to_be_visible()
        expect(button("清除搜索")).to_have_count(0)
        expect(main.get_by_role("status")).to_have_text("")
        page.wait_for_timeout(550)
        shot(f"{i}-after")
        report = probe.evaluate("stop=>stop()")
        report.update(previous=term, previousMatches=i,
                      detached=old.evaluate("el=>!el.isConnected"))
        print(width, json.dumps(report, ensure_ascii=False), flush=True)
        assert report["detached"] and report["frames"] >= 2
        assert len(report["clicks"]) == 1 and report["clicks"][0]["label"] == ENTRY
        assert report["samples"]
        for state in report["samples"]:
            assert state["filter"] == "" and state["expanded"] == 0
            assert sorted(state["titles"]) == sorted(TITLES)
        records.append(report)
    wheel()
    press(button("回到任务"))
    expect(page.get_by_text("任务", exact=True).first).to_be_visible()
    assert not errors
    return dict(width=width, input="touch" if width == 320 else "Enter", records=records, backToTasks=True)


if __name__ == "__main__":
    kit, output = map(Path, sys.argv[1:])
    output.mkdir()
    for w, h in [(320, 568), (1280, 844)]:
        with session(kit, w, h) as tab:
            result = revisit(tab, w, output)
        (output / f"{w}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    print("PASS")
