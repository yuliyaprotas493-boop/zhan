"""Two real same-owner tabs. Drafts never leave the editing tab."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect
from test_zhan_discussion_reply import run


def check(page, out):
    page.set_default_timeout(5000)
    topic = page.locator(".discussion")
    editor = topic.locator(".wish-editor")
    field = editor.locator("textarea")
    draft = topic.locator("article").filter(has_text="未写入的内容")
    button = lambda name: page.get_by_role("button", name=name, exact=True)
    answer = "这段回答只在这个标签里"
    material = "还没有核实的材料"
    origin = "本地交流记录"
    writes = []
    page.on("request", lambda r: writes.append(r.post_data_json) if r.method == "POST" else None)

    def escape(accept=False):
        dialogs = []
        page.once("dialog", lambda d: (dialogs.append(d.message), d.accept() if accept else d.dismiss()))
        page.keyboard.press("Escape")
        assert len(dialogs) == 1
        return dialogs[0]

    def protect():
        expect(button("返回")).to_be_disabled()
        expect(topic).to_have_attribute("data-protect-draft", "")
        page.locator(".sheet-body").dispatch_event("dblclick")
        bar = page.locator(".sheet-bar")
        bar.evaluate("""element => {
          for (const [type, clientX] of [["touchstart", 5], ["touchend", 250]]) {
            const touch = new Touch({identifier:1, target:element, clientX, clientY:12});
            element.dispatchEvent(new TouchEvent(type, {bubbles:true, touches:[touch], changedTouches:[touch]}));
          }
        }""")
        expect(topic).to_be_visible()
        assert page.evaluate("!dispatchEvent(new Event('beforeunload',{cancelable:true}))")

    button("记一件事").click()
    page.locator(".wish-form textarea").fill("我不知道自己想看什么，能不能先试一试？")
    button("仅讨论").click()
    button("添加做法").click()
    field.fill("在家读书")
    button("加入比较").click()
    button("修改想法").click()
    field.fill("经过修改的想法")
    escape(True)
    expect(editor).to_have_count(0)
    expect(topic).to_be_visible()
    before = topic.locator(".wish-question").first.inner_text()
    button("回答这个问题").click()
    field.fill(answer)
    field.evaluate("""element => {
      element.dispatchEvent(new CompositionEvent("compositionstart",{bubbles:true}));
      for (const isComposing of [true,false])
        element.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true,isComposing}));
      element.dispatchEvent(new CompositionEvent("compositionend",{bubbles:true}));
    }""")
    expect(field).to_have_value(answer)
    assert "回答" in escape()
    protect()
    expect(field).to_have_value(answer)

    reloads = []
    page.once("dialog", lambda d: (reloads.append(d.type), d.dismiss()))
    page.evaluate("location.reload()")
    expect(field).to_have_value(answer)
    assert reloads == ["beforeunload"]

    with page.expect_popup() as popup:
        page.evaluate("void window.open('about:blank')")
    other = popup.value
    other.set_default_timeout(5000)
    other.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc == urlsplit(page.url).netloc
                else route.abort())
    other.goto(page.url)
    other.locator("main .wish-row").first.press("Enter")
    peer = lambda name: other.get_by_role("button", name=name, exact=True)

    def pause():
        peer("暂时放下").click()
        expect(peer("继续考虑")).to_be_enabled()
        page.evaluate("dispatchEvent(new Event('focus'))")
        expect(draft).to_be_visible()
        expect(editor).to_have_count(0)
        expect(button("继续考虑")).to_be_enabled()
        protect()

    pause()
    expect(draft).to_contain_text(answer)
    expect(draft).to_contain_text(before)
    button("继续考虑").click()
    expect(button("继续考虑")).to_have_count(0)
    expect(draft).to_contain_text(answer)
    assert "回答" in escape()
    expect(draft).to_contain_text(answer)
    page.screenshot(path=out / "resumed.png")
    escape(True)
    button("补材料").first.click()
    editor.get_by_label("这份材料的作用").select_option("challenge")
    editor.get_by_label("材料出处").fill(origin)
    field.fill(material)
    assert "材料" in escape()
    other.evaluate("dispatchEvent(new Event('focus'))")
    pause()
    for value in ["质疑", "在家读书", origin, material]:
        expect(draft).to_contain_text(value)
    peer("撤回讨论").click()
    peer("确认撤回讨论").click()
    expect(other.locator(".discussion")).to_contain_text("已撤回，仅保留记录")
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(topic).to_contain_text("已撤回，仅保留记录")
    expect(draft).to_have_count(0)
    expect(topic).not_to_contain_text(material)
    assert page.evaluate("dispatchEvent(new Event('beforeunload',{cancelable:true}))")
    assert [w.get("kind") for w in writes] == [None, "option", "resume"]
    stored = page.evaluate("JSON.stringify([localStorage,sessionStorage])")
    for value in [answer, material, origin]:
        assert value not in str(writes) + stored
    button("返回").click()
    expect(topic).to_have_count(0)
    # The second tab authenticates with the shared cookie only.
    peer("返回").click()
    peer("记一件事").click()
    other.locator(".wish-form textarea").fill("午餐怎么安排？")
    peer("仅讨论").click()
    peer("回答这个问题").click()
    other.locator(".wish-editor textarea").fill(answer)
    button("菜单与对话").click()
    with page.expect_response("**/api/stage-e/session") as ended:
        button("断开连接").click()
    assert ended.value.status == 200
    other.evaluate("dispatchEvent(new Event('focus'))")
    expect(other.locator(".wish-editor")).to_have_count(0)
    expect(other.locator("[data-protect-draft]")).to_have_count(0)
    expect(other.locator("body")).not_to_contain_text(answer)
    other.close()
    print("Esc、组合输入、双击、滑退、刷新保护、两端暂停和恢复、撤回和断开清除通过。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    run(args.archive, args.dest, check)
