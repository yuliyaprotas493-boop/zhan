"""Use only the public trial UI. Hand-computed bounds, independent of the two calculators."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect
from test_zhan_discussion_reply import run

HEADER = "方案,一次性元,每月元,退出元,依据"
SHEET = HEADER + '\n租,0,10.11,0,"假设,出租"\n购入,60,0.10,0,假设自购'


def exercise(page, out):
    button = lambda name: page.get_by_role("button", name=name, exact=True)
    writes = []
    page.on("request", lambda r: writes.append(urlsplit(r.url).path)
            if r.method not in ("GET", "HEAD", "OPTIONS") else None)
    page.get_by_text("想比较报价或改软件？").click()
    expect(page.get_by_text("就能粘贴报价", exact=False)).to_be_visible()
    button("记一件事").click()
    page.locator(".wish-form textarea").fill("我想算算每月开销。")
    button("用表格试算费用").click()
    draft = page.locator(".quote-preview")
    result = draft.locator(".quote-result")
    price = result.locator(".cost-spot")
    picker = draft.get_by_label("选择报价文件")
    upload = lambda text: picker.set_input_files(dict(name="样例.csv",mimeType="text/csv",buffer=text.encode("utf-8-sig")))
    slide = result.get_by_role("slider")
    budget = draft.get_by_label("总预算（元）")

    def layout():
        assert draft.evaluate("""el => [el,...el.querySelectorAll('.quote-scroll,.quote-result,.cost-report,.quote-limits')].
            every(n => n.scrollWidth <= n.clientWidth+1 && n.getBoundingClientRect().right<=innerWidth+1)""")

    def evidence(name):
        result.scroll_into_view_if_needed()
        layout()
        page.screenshot(path=out / (name + ".png"), animations="disabled")

    button("用虚构示例试算").click()
    expect(price).to_contain_text("最低 ¥180")
    expect(result.locator(".cost-bands button")).to_have_count(2)
    expect(result.locator(".cost-bands button").first).to_contain_text("共享单车")
    expect(result.locator(".cost-bands button").last).to_contain_text("买车")
    evidence("three")
    slide.press("End")
    expect(price).to_contain_text("最低 ¥360")
    evidence("twelve")
    with page.expect_download() as download:
        button("下载试算说明").click()
    report = download.value.path().read_text()
    assert all(s in report for s in ("未送独审", "虚构示例", "3–5 个月", "6–12 个月", "¥360", "¥720", "¥1,080"))
    (out / "example.txt").write_text(report)
    upload(SHEET)
    expect(draft.locator("textarea")).to_have_value(SHEET)
    expect(result).to_be_hidden()
    button("试算").click()
    expect(price).to_contain_text("最低 ¥30.33")
    for _ in range(3):
        slide.press("ArrowRight")
    expect(price).to_contain_text("最低 ¥60.60")
    expect(result.locator(".cost-options")).to_contain_text("¥60.66")
    expect(result.locator(".cost-bands button").last).not_to_contain_text("并列")
    slide.press("End")
    expect(price).to_contain_text("最低 ¥61.20")
    prompts = []
    page.once("dialog",lambda d:(prompts.append(d.message),d.dismiss()))
    upload(SHEET.replace("60", "58"))
    expect(draft.get_by_text("正在读取报价表…")).to_have_count(0)
    expect(price).to_contain_text("最低 ¥61.20")
    expect(slide).to_have_value("12")
    assert len(prompts)==1 and "替换" in prompts[0]
    picker.set_input_files(dict(name="错误.csv",mimeType="text/csv",buffer=b"\xff\xfa"))
    expect(draft.get_by_role("alert")).to_contain_text("UTF-8")
    expect(price).to_contain_text("最低 ¥61.20")
    expect(slide).to_have_value("12")
    draft.locator("textarea").fill(SHEET.replace("10.11","10.111"))
    expect(result).to_be_hidden()
    button("试算").click()
    expect(draft.get_by_role("alert")).to_contain_text("第 2 行")
    expect(draft.get_by_role("alert")).to_contain_text("每月元")
    page.screenshot(path=out/"invalid.png")
    layout()
    draft.locator("textarea").fill(SHEET.replace(",", "\t").replace('"假设\t出租"', '假设租用').replace("10.11","10.10"))
    button("试算").click()
    band = result.locator(".cost-bands button").filter(has_text="并列")
    expect(band).to_contain_text("6 个月")
    band.click()
    expect(price).to_contain_text("最低 ¥60.60")
    evidence("tie")
    budget.fill("2")
    expect(result).to_be_hidden()
    button("试算").click()
    expect(result.locator(".cost-bands")).to_contain_text("都超预算")
    expect(price).to_contain_text("至少超出 ¥28.30")
    evidence("over")
    page.once("dialog", lambda d:d.dismiss())
    page.keyboard.press("Escape")
    expect(result).to_be_visible()
    page.once("dialog", lambda d:d.accept())
    button("返回").click()
    expect(page.locator(".wish-form textarea")).to_have_value("我想算算每月开销。")
    assert writes == ["/api/stage-e/deliberations/quote-preview"]*5, writes
    print("虚构三方案分段、UTF-8 CSV、TSV、6 分差、并列、全超预算、错误行列、取消替换、下载、原愿望保留均通过。仅本机试算请求 5 次。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    run(args.archive, args.dest, exercise)
