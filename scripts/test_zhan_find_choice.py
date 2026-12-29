"""Search the authorized current choice in a real temporary V9 trial."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_local_kit import serve
from zhan_local_kit import build


def exercise(page, width):
    writes = []
    page.on("request", lambda r: writes.append(urlsplit(r.url).path)
            if r.method not in ("GET", "HEAD", "OPTIONS") else None)
    button = lambda text: page.get_by_role("button", name=text, exact=True)
    menu = button("菜单与对话")
    query = page.get_by_role("searchbox", name="搜索工作台")
    results = page.get_by_role("group", name="搜索结果")
    rows = results.get_by_role("button")
    title = "周末去哪儿"
    first = "周末乘 Bus A 去河边"
    second = "骑车到松林"
    editor = page.locator(".wish-editor")
    topic = page.locator(".discussion")

    def save(name):
        button(name).click()
        expect(editor).to_be_hidden()

    def choose(name):
        page.locator(".wish-candidate").filter(has_text=name).get_by_role("button", name="考虑这个").click()
        editor.locator("textarea").fill("理由只留详情")
        save("记下这次选择")
        expect(button("取消选择")).to_be_enabled()

    def create(options):
        button("记一件事").click()
        page.locator(".wish-form textarea").fill(title)
        button("仅讨论").click()
        for name in options:
            button("添加做法").click()
            editor.locator("textarea").fill(name)
            save("加入比较")
        choose(options[0])

    def find(text, count=1, choice=None):
        before = writes.copy()
        if not query.is_visible():
            menu.click()
        query.fill(text)
        if count:
            expect(rows).to_have_count(count)
            if choice:
                expect(rows).to_contain_text("已选「" + choice + "」")
                expect(rows).to_contain_text(title)
                rows.click(trial=True)
                box = rows.bounding_box()
                assert box and box["x"] >= 0 and box["x"] + box["width"] <= width+1, box
                assert rows.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        else:
            expect(results.get_by_text("无匹配项")).to_be_visible()
            expect(rows).to_have_count(0)
        assert writes == before

    def open_match():
        query.press("Enter")
        expect(topic.get_by_role("heading", name=title, exact=True)).to_be_visible()
        expect(results).to_have_count(0)

    create([first,second])
    button("返回").click()
    find("周末",choice=first)  # One record matches both title and choice.
    find(" b US   a ",choice=first)
    find("松林",0)
    find("理由只留详情",0)
    find("河边",choice=first)
    open_match()
    button("记录实际结果").click()
    editor.locator("textarea").fill("观察只留详情")
    save("保存结果")
    choose(second)
    button("返回").click()
    find("河边",0)
    find("观察只留详情",0)
    find("骑车",choice=second)
    open_match()
    page.locator(".wish-candidate").filter(has_text=second).get_by_role("button", name="补材料").click()
    editor.locator("textarea").fill("证据只留详情")
    save("保存材料")
    expect(button("维持选择")).to_be_visible()
    button("返回").click()
    find("证据只留详情",0)
    find("骑车",0)  # Waiting for review.
    find("去哪儿")
    open_match()
    button("维持选择").click()
    expect(button("记录实际结果")).to_be_enabled()
    button("返回").click()
    find("骑车",choice=second)
    open_match()
    button("取消选择").click()
    expect(button("取消选择")).to_be_hidden()
    button("返回").click()
    find("骑车",0)
    find("去哪儿")
    open_match()
    choose(first)
    button("暂时放下").click()
    expect(button("继续考虑")).to_be_visible()
    button("返回").click()

    create(["南站乘地铁"])
    button("返回").click()
    find("去哪儿",2)
    find("南站",choice="南站乘地铁")
    open_match()
    button("撤回讨论").click()
    save("确认撤回讨论")
    button("返回").click()
    find("南站",0)
    find("去哪儿")
    find("河边",choice=first)
    open_match()
    expect(button("继续考虑")).to_be_visible()
    button("返回").click()
    page.reload()
    expect(page.get_by_text("任务",exact=True)).to_be_visible()
    find("河边",choice=first)

    # A second ordinary tab ends this disposable trial's session. No token or
    # storage manipulation, and no synthetic server responses.
    other = page.context.new_page()
    other.goto(page.url)
    expect(other.get_by_text("任务",exact=True)).to_be_visible()
    other.get_by_role("button",name="菜单与对话",exact=True).click()
    other.get_by_role("button",name="断开连接",exact=True).click()
    other.get_by_role("button",name="菜单与对话",exact=True).click()
    expect(other.get_by_placeholder("输入连接密钥")).to_be_visible()
    other.close()
    page.bring_to_front()
    if query.is_visible():
        query.fill("bus")
    expect(page.get_by_text("已选「" + first + "」",exact=False)).to_have_count(0)
    page.reload()
    menu.click()
    expect(page.get_by_placeholder("输入连接密钥")).to_be_visible()
    find("河边",0)
    assert writes and all(p.startswith("/api/stage-e/deliberations") for p in writes), writes


def run(root, python, chromium):
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        archive = Path(tmp) / "kit.zip"
        build(root, archive)
        browser = pw.chromium.launch(executable_path=chromium, args=["--disable-background-networking"])
        try:
            for width in (320, 390, 1280):
                folder = Path(tmp) / str(width)
                with ZipFile(archive) as z:
                    z.extractall(folder)
                with serve(folder, python) as (url, token):
                    context = browser.new_context(viewport={"width":width,"height":844},
                                                  is_mobile=width<800, has_touch=width<800)
                    blocked = []

                    def local(route):
                        if urlsplit(route.request.url).netloc == urlsplit(url).netloc and token not in route.request.url:
                            return route.continue_()
                        blocked.append(True)
                        return route.abort()

                    context.route("**/*", local)
                    context.set_default_timeout(9000)
                    page = context.new_page()
                    page.goto(url)
                    page.get_by_label("菜单与对话").click()
                    page.get_by_placeholder("输入连接密钥").fill(token)
                    page.get_by_role("button", name="连接", exact=True).click()
                    expect(page.get_by_text("任务",exact=True)).to_be_visible()
                    exercise(page,width)
                    assert not blocked
                    context.close()
                print(f"Chromium {browser.version}，宽 {width}，选中做法、撤销、暂停、刷新和失权通过。")
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--python",default="/usr/bin/python3")
    parser.add_argument("--chromium",default="/usr/bin/chromium")
    args = parser.parse_args()
    run(args.root,args.python,args.chromium)
