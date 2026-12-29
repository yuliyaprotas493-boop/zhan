"""Read-only V9 roster checks against a new temporary Linux trial project."""
import json
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urljoin

from playwright.sync_api import expect, sync_playwright

GROUPS = {"seats": "常设席位", "bots": "常驻 BOT", "operators": "本地执行成员"}
DIR = "/api/stage-e/directory"
PROFILES = "/api/stage-e/members/"
SIZES = [(320, 568), (390, 844), (1280, 844)]
kit, out = [Path(s).resolve() for s in sys.argv[1:]]
out.mkdir(parents=True, exist_ok=False)
manifest = json.loads((kit / "manifest.json").read_text())


def run(browser, url, login, width, height):
    touch = width < 500
    ctx = browser.new_context(viewport=dict(width=width, height=height),
                              is_mobile=touch, has_touch=touch, timezone_id="Asia/Shanghai",
                              color_scheme="light", service_workers="block")
    page = ctx.new_page()
    page.set_default_timeout(5000)
    status = {"revision": manifest["revision"], "chromium": browser.version,
              "viewport": [width, height], "touch": touch, "events": [], "issues": []}
    record = status["events"].append
    issue = status["issues"].append
    page.on("pageerror", lambda e: issue("browser error"))
    page.on("response", lambda res: record(["directory", res.status])
            if urlsplit(res.url).path == DIR else None)

    def guard(route):
        req = route.request
        if (urlsplit(req.url).netloc != urlsplit(url).netloc or login in req.url
                or (req.method != "GET" and urlsplit(req.url).path != "/api/stage-e/session")):
            issue("blocked request")
            return route.abort()
        route.continue_()

    page.route("**/*", guard)
    drawer = page.get_by_role("complementary", name="工具抽屉")
    roster = drawer.get_by_role("region", name="成员与职责")
    fields = drawer.get_by_role("searchbox").or_(drawer.get_by_role("textbox"))
    first = fields.first

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def press(node):
        node.tap() if touch else node.click()

    def snap(tag):
        page.wait_for_timeout(280)
        assert not page.locator("input[type=password]:visible").count()
        assert login not in page.locator("body").inner_text()
        page.screenshot(path=out / f"{width}-{tag}.png")

    def loaded(action):
        with page.expect_response(urljoin(url, DIR)) as event:
            action()
        response = event.value
        assert response.status == 200
        payload = response.json()
        expect(button("刷新名册")).to_be_visible()
        return payload

    def position():
        return roster.evaluate("el => [el.scrollTop, el.scrollWidth-el.clientWidth]")

    def matches(query):
        page.wait_for_timeout(180)
        actual = {}
        for k, label in GROUPS.items():
            group = roster.get_by_role("region", name=label, exact=True)
            rows = group.get_by_role("button")
            actual[k] = rows.evaluate_all("""els => els.filter(el =>
                !el.closest('h3') && el.getClientRects().length)
                .map(el => el.innerText.split('\\n')[0].trim())""")
        expected = {k: [n for n in names[k] if query in n] for k in GROUPS}
        record(["query", query, actual])
        if expected != actual:
            issue(["mismatch", query, expected])
        if position()[1] > 1:
            issue(["horizontal overflow", query])

    def profile(name, keyboard=False):
        row = button(name)
        if keyboard:
            for _ in range(24):
                if row.evaluate("e=>e===document.activeElement"):
                    break
                page.keyboard.press("Tab")
            expect(row).to_be_focused()
        else:
            row.scroll_into_view_if_needed()
        expect(row).to_be_in_viewport()
        before = position()[0]
        with page.expect_response(lambda r: urlsplit(r.url).path.startswith(PROFILES)) as event:
            page.keyboard.press("Enter") if keyboard else press(row)
        response = event.value
        assert response.status == 200 and response.json()["id"] == ids[name]
        panel = drawer.get_by_role("region", name="成员档案")
        expect(panel.get_by_role("heading", name=name, exact=True)).to_be_visible()
        if name == "文件核验员 3":
            snap("profile")
        loaded(lambda: press(button("返回成员名册")))
        page.wait_for_timeout(250)
        expect(row).to_be_visible()
        after = position()[0]
        focused = row.evaluate("el=>el===document.activeElement")
        record(["profile id matched", name, "scroll", before, after, "focus", focused])
        if not focused or abs(before-after) > 2:
            issue(["return", name, focused, before, after])
        if searchable and first.input_value() != query:
            issue(["query lost", name])

    try:
        page.goto(url)
        press(button("菜单与对话"))
        page.get_by_placeholder("输入连接密钥").fill(login)
        press(button("连接"))
        expect(page.get_by_text("任务", exact=True)).to_be_visible()
        press(button("菜单与对话"))
        local = urljoin(url, DIR)
        page.route(local, lambda r: r.abort("failed"), times=1)
        press(button("成员名册"))
        expect(roster).to_contain_text("未能读取名册")
        record(["initial load interrupted", roster.inner_text()])
        data = loaded(lambda: press(button("刷新名册")))
        names = {k: [m["name"] for m in data[k]] for k in GROUPS}
        status["source"] = names
        ids = {m["name"]: m["id"] for m in data["operators"]}
        assert list(map(len, names.values())) == [7, 14, 5]
        assert len(set(ids.values())) == 5
        matches("")
        snap("start")
        searchable = fields.count() > 0 and first.is_editable()
        status["editable"] = searchable
        if searchable:
            expect(first).to_be_in_viewport(ratio=1)
            record(["field", first.bounding_box(), first.aria_snapshot()])
            press(first)
            for letter in "一席":
                page.keyboard.insert_text(letter)
                matches(first.input_value())
            for query in ["核验员", "", "总", "待任命", ".*", "核验员 3", "核验员"]:
                first.fill(query)
                matches(query)
                if query == "总":
                    snap("groups")
                if query == "待任命" and touch:
                    snap("empty")
            for number in (3, 1, 2, 4):
                first.focus()
                profile(f"文件核验员 {number}", keyboard=not touch)
                matches(query)
            query = ""
            first.fill("")
            matches("")
        else:
            issue("no editable field after loading all groups")
        press(button("查看本项目执行成员 ↓"))
        page.wait_for_timeout(250)
        expect(button("文件核验员 3")).to_be_in_viewport()
        if position()[0] <= 0:
            issue("jump did not scroll")
        profile("文件核验员 4", keyboard=False)
        press(button("回到开头 ↑"))
        page.wait_for_timeout(250)
        record(["back to start", position()])
        if position()[0] != 0:
            issue("back to start did not scroll")
        if searchable:
            first.fill("总")
        # A real anonymous GET to the same temporary project, no forged response.
        ctx.clear_cookies()
        page.route(local, lambda r: r.continue_(headers={"Accept": "application/json"}))
        with page.expect_response(local) as event:
            press(button("刷新名册"))
        assert event.value.status in (401, 403)
        expect(roster).to_contain_text("未能读取名册")
        record(["authorization absent", roster.inner_text()])
        if fields.count() or any(button(name).count() for nameset in names.values() for name in nameset):
            issue("stale directory after denial")
        snap("denied")
        page.unroute(local)
        loaded(lambda: press(button("刷新名册")))
        record(["retry", first.input_value() if searchable else None])
        press(button("返回工作台菜单"))
        press(button("断开连接"))
        expect(button("成员名册")).to_have_count(0)
        record(["disconnected"])
        status["finished"] = True
    finally:
        (out / f"{width}.json").write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n")
        ctx.close()
    return status["issues"]


def main():
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        proc = subprocess.Popen([sys.executable, "-B", str(kit / "start.py"),
                                 "--port", "0", "--data", str(data)],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            url = proc.stdout.readline().split()[0]
            assert urlsplit(url).hostname == "127.0.0.1" and urlsplit(url).path == "/stage-e-genui.html"
            login = json.loads((data / "work/.owner").read_text())
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
                                             args=["--disable-background-networking"])
                for width, height in SIZES:
                    issues = run(browser, url, login, width, height)
                    print(width, issues, flush=True)
                    failures += len(issues)
                browser.close()
        finally:
            proc.send_signal(signal.SIGINT)
            proc.communicate(timeout=8)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
