"""Exercise a fresh, unmodified trial through Chromium. Isolated, owner-only, never dispatched."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from test_zhan_local_kit import connect, serve


def check(page, out):
    button = lambda name: page.get_by_role("button", name=name, exact=True)
    editor = page.locator(".wish-editor")
    topic = page.locator(".discussion")
    question = topic.locator(".wish-question").first
    text = "我不知道自己想看什么，能不能先试一试？"
    answer = "我想安静，不想听人说话。"
    writes = []
    page.on("request", lambda r: writes.append(urlsplit(r.url).path)
            if r.method not in ("GET", "HEAD", "OPTIONS") else None)
    button("记一件事").click()
    page.locator(".wish-form textarea").fill(text)
    button("仅讨论").click()
    expect(button("回答这个问题")).to_be_enabled()
    before = question.inner_text()
    expect(topic).to_contain_text("一小段没有对白的风景")
    button("回答这个问题").click()
    expect(editor.locator("textarea")).to_be_focused()
    editor.locator("textarea").fill(answer)
    prompts = []
    page.once("dialog", lambda d: (prompts.append(d.message), d.dismiss()))
    button("取消").click()
    assert len(prompts) == 1 and "回答" in prompts[0]
    expect(editor.locator("textarea")).to_have_value(answer)
    assert len(writes) == 1
    button("保存回答").click()
    expect(editor).to_be_hidden()
    expect(question).not_to_have_text(before)
    expect(topic.locator(".wish-event").first).to_contain_text(answer)
    expect(topic).to_contain_text("留两分钟独处")
    expect(topic).not_to_contain_text("一小段没有对白的风景")
    expect(button("取消选择")).to_have_count(0)
    assert len(writes) == 2
    question.scroll_into_view_if_needed()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=out / "answer.png")
    button("回答这个问题").click()
    editor.locator("textarea").fill("先看画还是去读书？")
    button("保存回答").click()
    expect(button("加入「先看画」")).to_be_enabled()
    button("加入「先看画」").click()
    button("加入「去读书」").click()
    expect(topic.locator(".wish-candidate")).to_have_count(2)
    expect(button("取消选择")).to_have_count(0)
    topic.locator(".wish-candidate").filter(has_text="去读书").get_by_role("button", name="考虑这个").click()
    editor.locator("textarea").fill("家里有现成的书")
    button("记下这次选择").click()
    expect(button("取消选择")).to_be_enabled()
    assert len(writes) == 6
    page.reload()
    button("菜单与对话").click()
    query = page.get_by_role("searchbox", name="搜索工作台")
    query.fill("去读书")
    result = page.get_by_role("group", name="搜索结果").get_by_role("button")
    expect(result).to_have_count(1)
    expect(result).to_contain_text("已选「去读书」")
    page.screenshot(path=out / "retrieve.png")
    result.click()
    expect(button("取消选择")).to_be_enabled()
    topic.locator(".wish-history summary").click()
    with page.expect_download() as download:
        button("下载讨论记录").click()
    body = download.value.path().read_text()
    for line in [text, before, answer, "先看画还是去读书？", "家里有现成的书"]:
        assert line in body
    (out / "discussion.txt").write_text(body)
    assert len(writes) == 6 and all(w.startswith("/api/stage-e/deliberations") for w in writes)
    button("返回").click()
    page.reload()
    button("查看全部想法").click()
    main = page.get_by_role("main")
    search = main.get_by_role("searchbox")
    search.fill("现成的书")
    expect(main.locator(".wish-row")).to_have_count(0)
    search.fill("去读书")
    expect(main.locator(".wish-row")).to_have_count(1)
    expect(main.get_by_text("已选「去读书」")).to_be_visible()
    assert len(writes) == 6
    page.screenshot(path=out / "find-list.png")
    button("记一件事").click()
    page.locator(".wish-form textarea").fill("不想独处，想和熟悉的人聊天。")
    button("仅讨论").click()
    expect(topic).to_contain_text("不会联系任何人")
    expect(topic).not_to_contain_text("两分钟独处")
    page.screenshot(path=out / "preference.png")
    button("回答这个问题").click()
    editor.locator("textarea").fill("今天不想再跟人聊天了，只想安静一会儿")
    button("保存回答").click()
    expect(topic).to_contain_text("两分钟独处")
    expect(topic).not_to_contain_text("和熟人分享")
    assert len(writes) == 8 and all(w.startswith("/api/stage-e/deliberations") for w in writes)
    print(f"原问答、取消、后续二选一、两处重查、导出、否定和改口相符，{len(writes)} 次私有记录写入，零派工请求。")


def run(archive, dest, exercise=check):
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            print("Chromium", browser.version)
            for width in (320, 390, 1280):
                print("宽度", width, flush=True)
                folder = Path(tmp) / str(width)
                out = dest / str(width)
                out.mkdir(exist_ok=True, parents=True)
                with ZipFile(archive) as zip_file:
                    zip_file.extractall(folder)
                with serve(folder, "/usr/bin/python3") as (url, token):
                    page, blocked = connect(browser, url, token, width)
                    errors = []
                    page.on("pageerror", lambda e: errors.append(e.name))
                    try:
                        exercise(page, out)
                        assert not errors and not blocked
                    except Exception:
                        page.screenshot(path=out / "failure.png")
                        raise
                    finally:
                        page.context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    run(args.archive, args.dest)
