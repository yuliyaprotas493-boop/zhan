"""Exercise a real, explicitly configured local rehearsal. One submission, no signatures or acceptance."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
from time import monotonic, time_ns
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect
from test_zhan_local_kit import connect


ORDERS = {
    "handover": ("交接前查重并生成校验清单", "核对交接资料", {
        "下载查重报告": "DUPLICATES.json", "下载校验清单": "SHA256SUMS"}),
    "duplicates": ("查找内容相同的文件", "找重复文件", {"下载完整交付": "DUPLICATES.json"}),
    "questions": ("这三份文件里有没有内容一模一样的？给我指出来就行，别删。", "", {"下载完整交付": "DUPLICATES.json"}),
    "inventory": ("生成项目文件校验清单", "留一份校验清单", {"下载完整交付": "SHA256SUMS"}),
    "costs": ("按预算比较方案总成本", "", {"下载成本报告": "COSTS.json"}),
}


def observed(args):
    data, dest = args.data, args.output
    log = args.log or data.with_suffix(".log")
    url, = set(re.findall(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html", log.read_text()))
    work = data / "work"
    public = json.loads((work / "authority.json").read_bytes())
    assert public["rehearsal"] is True and "development" not in public
    assert public["reviewer"]["family"] == "zhan.local.recompute.v1." + args.kind
    title, choice, artifacts = ORDERS[args.kind]
    goals = list((work / "goals").glob("g-*"))
    assert len(goals) == (0 if args.action == "submit" else 1)
    key = json.loads((work / ".owner").read_bytes())
    dest.mkdir(mode=0o700)
    posts, dialogs = [], []
    results = dict(action=args.action, title=title, width=args.width, posts=posts)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
        results["chromium"] = browser.version
        page, blocked = connect(browser,url,key,args.width)
        page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
        page.on("request", lambda r: posts.append(urlsplit(r.url).path) if r.method=="POST" else None)

        def button(text):
            return page.get_by_role("button",name=text,exact=True).first

        try:
            if args.action == "submit":
                page.get_by_label("记一件事").click()
                field = page.locator("textarea#wish")
                if choice:
                    button(choice).click()
                else:
                    field.fill(title)
                expect(field).to_have_value(title)
                for _, option, _ in ORDERS.values():
                    if args.kind == "questions" and option == "找重复文件":
                        continue
                    if option and option != choice:
                        expect(button(option)).to_have_count(0)
                page.screenshot(path=dest / "order.png")
                start = monotonic()
                results["clickNs"] = time_ns()
                with page.expect_response(lambda r: r.url.endswith("/goals") and r.request.method=="POST",
                                          timeout=30000) as sent:
                    button("交给绽" if args.kind == "questions" else "开始办理").click()
                response = sent.value
                assert response.ok, response.status
                body = response.json()
                results.update(goal=body["id"],status=body["status"],firstMs=round(1000*(monotonic()-start)))
                assert re.fullmatch("g-[a-f0-9]{10}",body["id"]) and body["text"] == title
                if args.kind == "questions":
                    results["responsibility"] = body["projectDelivery"]["work"].get("responsibility")
                    assert posts == ["/api/stage-e/intent-preview", "/api/stage-e/goals"]
                assert posts.count("/api/stage-e/goals")==1 and set(posts) <= {
                    "/api/stage-e/goals","/api/stage-e/intent-preview"}
            else:
                goal, = goals
                results["goal"] = goal.name
                assert json.loads((goal / "meta.json").read_bytes())["text"] == title
                expect(page.locator(".order-progress")).to_be_visible(timeout=15000)
                results["phase"] = page.locator(".order-progress").inner_text()
                page.screenshot(path=dest/"progress.png")
                if args.action=="download":
                    button("查看交付").click()
                    expect(button("演练签收")).to_be_visible()
                    if args.kind == "questions":
                        people = page.get_by_role("region", name="本单分工")
                        expect(people).to_be_visible()
                        expect(people).to_contain_text("由你查看并决定是否签收")
                        expect(people).to_contain_text("已提交汇总")
                        expect(people).to_contain_text("3/3 份，汇总已通过")
                        expect(people.locator(".order-members button")).to_have_count(3)
                        results["roles"] = people.inner_text()
                        people.scroll_into_view_if_needed()
                        page.screenshot(path=dest/"roles.png")
                    results["artifacts"] = {}
                    for label, name in artifacts.items():
                        link = page.get_by_role("link",name=label,exact=True).first
                        link.scroll_into_view_if_needed()
                        with page.expect_download(timeout=12000) as downloaded:
                            link.click()
                        downloaded.value.save_as(dest/name)
                        raw = (dest/name).read_bytes()
                        assert raw and downloaded.value.suggested_filename == name
                        results["artifacts"][name] = sha256(raw).hexdigest()
                    page.screenshot(path=dest/"delivery.png")
                else:
                    expect(button("查看交付")).to_have_count(0)
                    expect(button("演练签收")).to_have_count(0)
                assert not posts
            assert not dialogs and not blocked
        except Exception:
            page.screenshot(path=dest / "exception.png")
            raise
        finally:
            browser.close()
            results.update(closedNs=time_ns(),dialogs=dialogs,external=len(blocked))
            (dest / "browser.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
    assert not list(work.glob("goals/*/acceptance.json"))
    print(json.dumps(results,ensure_ascii=False))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("data", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("kind",choices=ORDERS)
    cli.add_argument("action",choices=["submit","download","pending"])
    cli.add_argument("--log",type=Path)
    cli.add_argument("--width",type=int,default=390)
    observed(cli.parse_args())
