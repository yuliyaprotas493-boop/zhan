"""Check private previews in a disposable local kit, with two same-owner tabs."""
import argparse
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect
from test_zhan_discussion_reply import run


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def exercise(page, out):
    goal = "生成项目文件校验清单"
    choice = "蓝鹊归档法"
    secret = "请保密，周末想试一下琥珀陶艺"
    hidden = "已隐藏的想法"
    topic = page.locator(".discussion")
    rows = page.locator("main .wish-row")
    writes, errors = [], []
    base = "/api/stage-e/deliberations"

    def guard(route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc != urlsplit(page.url).netloc:
            errors.append("external")
            return route.abort()
        if req.method not in ("GET", "HEAD", "OPTIONS"):
            writes.append(url.path)
            if url.path != "/api/stage-e/session" and not (
                req.method == "POST" and (url.path == base or
                                          url.path.startswith(base + "/") and url.path.endswith("/events"))
            ):
                errors.append(url.path)
                return route.abort()
        return route.fallback()

    def capture(tab, name):
        assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
        tab.screenshot(path=out / (name + ".png"))

    def masked(tab):
        for term in (goal, choice, secret, "琥珀陶艺"):
            expect(tab.locator("body")).not_to_contain_text(term)

    def search(tab, menu, terms, count):
        if menu:
            button(tab, "菜单与对话").click()
            results = tab.get_by_role("group", name="搜索结果")
            found = results.get_by_role("button")
            status = results.get_by_role("status")
        else:
            button(tab, "查看全部想法").click()
            found = tab.locator("main .wish-row")
            status = tab.locator(".wish-filter").get_by_role("status")
        field = tab.get_by_role("searchbox", name="搜索工作台" if menu else "搜索想法标题或已选做法")
        for term in terms:
            field.fill(term)
            expect(status).to_contain_text("无匹配项" if menu else "没有匹配的想法")
            expect(found).to_have_count(0)
        field.fill(hidden)
        expect(found).to_have_count(count)
        expect(found.first).to_contain_text(hidden)
        masked(tab)
        capture(tab, ("menu" if menu else "list") + str(count))
        return found

    page.route("**/*", guard)
    button(page, "记一件事").click()
    button(page, "留一份校验清单").click()
    expect(page.locator(".wish-form textarea")).to_have_value(goal)
    expect(button(page, "开始办理")).to_be_enabled()
    page.get_by_role("checkbox", name="仅讨论，隐藏列表预览").check()
    expect(button(page, "开始办理")).to_have_count(0)
    capture(page, "file")
    button(page, "仅讨论").click()
    expect(topic).to_contain_text(goal)
    expect(button(page, "恢复列表预览")).to_be_enabled()
    assert writes == [base]
    button(page, "添加做法").click()
    topic.locator(".wish-editor textarea").fill(choice)
    button(page, "加入比较").click()
    button(page, "考虑这个").click()
    button(page, "记下这次选择").click()
    expect(button(page, "取消选择")).to_be_enabled()
    button(page, "返回").click()
    page.reload()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text(hidden)
    masked(page)
    capture(page, "home")
    search(page, False, (goal, choice), 1).press("Enter")
    expect(topic).to_contain_text(goal)
    expect(button(page, "取消选择")).to_be_enabled()
    button(page, "返回").click()
    page.reload()
    search(page, True, (goal, choice), 1).click()
    expect(topic).to_contain_text(choice)
    prompts = []
    for accept in (False, True):
        page.once("dialog", lambda d: (prompts.append(d.message), d.accept() if accept else d.dismiss()))
        button(page, "恢复列表预览").click()
        expect(button(page, "隐藏列表预览" if accept else "恢复列表预览")).to_be_enabled()
        assert len(writes) == 3 + int(accept)
    assert len(prompts) == 2 and all("搜索" in p for p in prompts)

    with page.expect_popup() as popup:
        page.evaluate("void window.open('about:blank')")
    peer = popup.value
    peer.route("**/*", guard)
    peer.on("pageerror", lambda err: errors.append(err.name))
    peer.goto(page.url)
    expect(peer.locator("main .wish-row")).to_contain_text(goal)
    button(peer, "菜单与对话").click()
    peer.get_by_role("searchbox", name="搜索工作台").fill(choice)
    results = peer.get_by_role("group", name="搜索结果")
    expect(results).to_contain_text("已选「" + choice + "」")
    capture(peer, "restored")
    button(page, "隐藏列表预览").click()
    expect(button(page, "恢复列表预览")).to_be_enabled()
    peer.evaluate("dispatchEvent(new Event('focus'))")
    expect(results).to_contain_text("无匹配项")
    masked(peer)
    capture(peer, "rehidden")
    button(page, "返回").click()
    button(page, "记一件事").click()
    page.locator(".wish-form textarea").fill(secret)
    expect(page.get_by_role("checkbox", name="仅讨论，隐藏列表预览")).not_to_be_checked()
    button(page, "仅讨论").click()
    expect(topic).to_contain_text(secret)
    expect(button(page, "恢复列表预览")).to_be_enabled()
    button(page, "返回").click()
    page.reload()
    expect(rows.filter(has_text=hidden)).to_have_count(2)
    masked(page)
    search(page, False, ("琥珀陶艺", goal, choice), 2)
    peer.reload()
    search(peer, True, ("琥珀陶艺", goal, choice), 2).first.click()
    expect(peer.locator(".discussion")).to_contain_text(secret)
    assert len(writes) == 6 and writes.count(base) == 2
    button(page, "菜单与对话").click()
    with page.expect_response("**/api/stage-e/session") as ended:
        button(page, "断开连接").click()
    assert ended.value.status == 200
    peer.evaluate("dispatchEvent(new Event('focus'))")
    for tab in (page, peer):
        expect(tab.locator(".discussion")).to_have_count(0)
        expect(tab.locator("body")).not_to_contain_text(hidden)
        masked(tab)
    capture(peer, "revoked")
    peer.close()
    assert not errors and len(writes) == 7 and writes[-1] == "/api/stage-e/session"
    print("手动与原话隐藏、主页、双搜索、重开、取消恢复、恢复再隐藏、跨标签、刷新及断开清除通过。6 次讨论写入，零派工。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    print("SHA256", sha256(args.archive.read_bytes()).hexdigest())
    run(args.archive, args.dest, exercise)
