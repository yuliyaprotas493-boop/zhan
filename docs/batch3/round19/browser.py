"""Check the same HTML bytes offline in Chromium. No API, account, model or network."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from stage_e.costs import evaluate, parse

URL = "https://workbook.localhost/"
EVIDENCE = Path(__file__).resolve().parent.parent / "round17/evidence"
errors = []


def visit(browser, width, html):
    page = browser.new_page(viewport={"width":width,"height":900 if width > 760 else 844},
                            is_mobile=width < 760, has_touch=width < 760, service_workers="block")
    page.set_default_timeout(6000)
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("dialog", lambda d: (errors.append(d.type), d.dismiss()))
    page.on("console", lambda m: errors.append(m.text[:90]) if m.type == "error" else None)

    def local(route):
        if route.request.url == URL and route.request.method == "GET":
            route.fulfill(body=html, content_type="text/html; charset=utf-8")
        else:
            errors.append("unexpected request")
            route.abort()
    page.route("**/*", local)
    page.goto(URL)
    return page


def fit(page):
    assert page.evaluate("""document.documentElement.scrollWidth <= innerWidth &&
      !document.querySelector('[src]') && localStorage.length === 0 && sessionStorage.length === 0""")
    assert not errors, errors


def download(page, name):
    with page.expect_download() as got:
        page.get_by_role("button", name=name, exact=True).click()
    return got.value.path().read_bytes()


def sample(page, width, out):
    expect(page.locator(".stage")).to_contain_text("9 份签名有效")
    expect(page.locator(".f-summary")).to_contain_text("租用、购入并列最低")
    expect(page.locator(".best")).to_have_count(2)
    fit(page)
    page.screenshot(path=out / f"{width}-start.png", animations="disabled")
    slider = page.get_by_role("slider", name="使用月数")
    chart = page.locator(".f-area svg")
    chart.click(position={"x":1, "y":40})
    expect(slider).to_have_value("3")
    expect(page.locator(".f-total")).to_have_text("¥1,600")
    page.locator(".cost-bands button").last.click()
    expect(slider).to_have_value("7")
    slider.press("End")
    expect(slider).to_have_value("12")
    expect(page.locator(".f-total")).to_have_text("¥3,700")
    expect(page.locator(".cost-spot")).to_contain_text("最低 ¥3,700")
    for choice, quote in (("租用","甲"),("购入","乙"),("定制","丙")):
        offer = page.locator(".cost-options details").filter(has_text=choice)
        offer.locator("summary").click()
        expect(offer.get_by_text("演练报价"+quote)).to_be_visible()
    page.get_by_text("再核验一次").click()
    expect(page.locator(".evidence [role=status]")).to_contain_text("复核完成，9 份签名有效")
    page.locator(".evidence summary").click()
    assert download(page,"下载原始报告 ↓") == (EVIDENCE / "browser/COSTS.json").read_bytes()
    for name in ("租用","购入","定制","预算"):
        assert download(page,name+".json") == (EVIDENCE / "input" / (name+".json")).read_bytes()
    merged = json.loads(download(page, "下载 34 份核验原件"))
    assert len(merged) == 34
    for path, text in merged.items():
        p = (EVIDENCE / path).resolve()
        assert p.is_relative_to(EVIDENCE)
        raw = p.read_bytes()
        assert (b64encode(raw) if path.endswith(".sig") else raw) == text.encode()
    fit(page)


def draft(page, width, out):
    page.get_by_text("用自己的报价").click()
    expect(page.locator(".evidence")).to_have_count(0)
    expect(page.get_by_role("slider")).to_have_value("12")
    expect(page.locator(".state-row")).to_contain_text("未送独审")
    budget = page.locator(".limits input").first
    for item, bad in ((budget, "123456789.678"), (page.locator(".limits input").last, "1000"),
                      (page.locator(".quote-row").first.get_by_label("每月费用"),"987654321.123")):
        old = item.input_value()
        item.fill(bad)
        expect(item).to_have_value(bad)
        expect(page.get_by_role("button", name="下载报价文件")).to_be_disabled()
        expect(page.locator(".output")).to_have_count(0)
        item.fill(old)
    budget.fill("1000.051")
    expect(page.get_by_role("button", name="下载报价文件")).to_be_disabled()
    expect(page.locator(".output")).to_have_count(0)
    budget.fill("1000.05")
    expect(page.locator(".cost-spot")).to_contain_text("至少超出 ¥2,699.95")
    page.get_by_text("＋ 添加方案").click()
    last = page.locator(".quote-row").last
    last.get_by_label("方案名").fill("租用")
    expect(page.locator(".error")).to_contain_text("重复")
    last.get_by_label("方案名").fill("按季租用")
    last.get_by_label("每月费用").fill("80.01")
    last.get_by_label("退出费用").fill("1.20")
    last.get_by_label("报价依据").fill("演练单 D")
    expect(page.locator(".f-total")).to_have_text("¥961.32")
    expect(page.locator(".best")).to_contain_text("按季租用")
    fit(page)
    data = download(page, "下载报价文件")
    with ZipFile(BytesIO(data)) as files:
        assert not files.testzip()
        assert files.namelist() == ["预算.json"] + [f"方案{i:02}.json" for i in range(1, 5)]
        report = evaluate(parse({p:files.read(p) for p in files.namelist()}))
        assert report["budgetFen"] == 100005
        assert report["bands"] == [dict(best=["按季租用"], **{"from":3}, through=12)]
        assert next(o["lastFen"] for o in report["options"] if o["name"] == "按季租用") == 96132
    archive = out / "draft.zip"
    if archive.exists():
        assert data == archive.read_bytes()
    else:
        archive.write_bytes(data)
    page.get_by_text("看试算结果 ↓").click()
    expect(page.locator(".f-total")).to_be_in_viewport(ratio=.98)
    page.wait_for_function("""() => Math.abs(document.querySelector('.output').getBoundingClientRect().top - 14) < 2""")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))")
    page.screenshot(path=out / f"{width}-draft.png", animations="disabled")
    page.get_by_role("slider").press("Home")
    page.get_by_text("返回已审样例").click()
    expect(page.get_by_role("slider")).to_have_value("12")
    expect(page.locator(".f-total")).to_have_text("¥3,700")
    page.get_by_text("用自己的报价").click()
    expect(page.get_by_role("slider")).to_have_value("3")
    expect(budget).to_have_value("1000.05")
    page.reload()
    page.get_by_text("用自己的报价").click()
    expect(budget).to_have_value("5000.00")
    file = page.locator("input[type=file]")
    file.set_input_files(archive)
    expect(budget).to_have_value("1000.05")
    file.set_input_files(archive)
    expect(page.get_by_text("打开上次的报价文件")).to_be_enabled()
    page.get_by_text("撤销打开").click()
    expect(budget).to_have_value("5000.00")
    file.set_input_files(archive)
    expect(budget).to_have_value("1000.05")
    file.set_input_files({"name":"bad.zip","mimeType":"application/zip","buffer":data[:-1]})
    expect(page.locator(".error")).to_contain_text("ZIP")
    expect(page.locator(".restore")).not_to_contain_text("已打开")
    expect(page.locator(".error")).to_contain_text("仍保留当前草稿")
    expect(budget).to_have_value("1000.05")
    assert download(page,"下载报价文件") == data
    fit(page)
    print(width,"PASS 34 originals, tie, slider, budget, 4 quotes, CRC, reopen, undo, invalid file",flush=True)


def boundaries(page):
    page.locator("input[type=file]").set_input_files([])
    rows = page.locator(".quote-row")
    while rows.count() > 2:
        rows.last.get_by_role("button").click()
    expect(rows.first.get_by_role("button")).to_be_disabled()
    limits = page.locator(".limits input")
    limits.nth(2).fill("120")
    limits.nth(1).fill("120")
    expect(page.locator(".cost-slider")).to_have_count(0)
    rows.first.get_by_label("方案名").fill("A"*48)
    rows.first.get_by_label("报价依据").fill("<button>只是备注</button>")
    for i in range(2,32):
        page.get_by_text("＋ 添加方案").click()
        rows.last.get_by_label("方案名").fill("方案"+str(i))
        rows.last.get_by_label("报价依据").fill("练习")
    expect(page.get_by_text("＋ 添加方案")).to_be_disabled()
    expect(page.locator(".cost-options details")).to_have_count(32)
    expect(page.get_by_role("button",name="只是备注")).to_have_count(0)
    for i in (0,1):
        rows.nth(i).get_by_label("每月费用").fill("999999999.99")
    expect(page.locator(".f-total")).to_have_text("¥0")
    fit(page)
    print("PASS 2/32 options, 120 months, zero price, maximum rate, visible labels stay text")


def errors_only(browser, html):
    before, body = html.split(b'<script id="data" type="application/json">',1)
    data, end = body.split(b"</script>",1)
    for kind in ("quote","approval","malformed"):
        obj = json.loads(data)
        path = "input/租用.json" if kind=="quote" else next(p for p in obj["files"] if p.endswith(".sig"))
        obj["files"][path] = "?" + obj["files"][path][1:]
        payload = b"{" if kind == "malformed" else json.dumps(obj).replace("<","\\u003c").encode()
        bad = html.replace(data, payload, 1)
        page = visit(browser,390,bad)
        expect(page.locator(".error").first).to_contain_text("原样例未显示")
        expect(page.locator(".output,.evidence,nav")).to_have_count(0)
        expect(page.locator(".quote-row")).to_have_count(2)
        expect(page.locator(".quote-row").first.get_by_label("方案名")).to_have_value("")
        fit(page)
        page.close()
    print("PASS damaged quote, signature or unreadable data leaves only an empty draft")


def main():
    source, out = map(Path,sys.argv[1:3])
    out.mkdir(exist_ok=True)
    html = source.read_bytes()
    print(sha256(html).hexdigest(),len(html),"bytes",flush=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        print("Chromium",browser.version)
        for width in (1366,390,320,768):
            page = visit(browser,width,html)
            sample(page,width,out)
            draft(page,width,out)
            if width == 320:
                boundaries(page)
            page.close()
        errors_only(browser,html)
        browser.close()
    assert not errors, errors
    print("PASS no dialogs, page errors, unexpected requests or persisted local/session state")


if __name__ == "__main__":
    main()
