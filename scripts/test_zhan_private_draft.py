"""Real Chromium, fresh loopback trials only. Print counts and check names, never content or keys."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_zhan_local_kit import serve

SESSION = "/api/stage-e/session"
FIELD = ".wish-form textarea"


def require(ok):
    if not ok:
        raise AssertionError("private draft invariant")


class Exercise:
    def __init__(self, context, url, report, baseline):
        self.out, self.baseline = report, baseline
        self.marker = secrets.token_hex(12)
        self.origin = urlsplit(url).netloc
        self.failures = []
        self.dialogs = []
        self.page = page = context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: self.failures.append("script"))
        page.on("dialog", self.dialog)
        page.on("websocket", lambda ws: self.failures.append("socket"))
        context.route("**/*", self.guard)
        self.field = page.locator(FIELD)
        self.step("load")
        page.goto(url)

    def step(self, name):
        self.out["step"] = name
        require(not self.failures)

    def guard(self, route):
        req = route.request
        parts = urlsplit(req.url)
        if parts.scheme != "http" or parts.netloc != self.origin:
            self.failures.append("off-origin")
            return route.abort()
        body = (req.post_data_buffer or b"").decode("utf-8", errors="replace")
        if self.marker in unquote(req.url + body + str(req.all_headers())):
            self.out["draftRequests"] += 1
            self.failures.append("draft-request")
            return route.abort()
        if req.method not in ("GET","HEAD","OPTIONS"):
            if req.method != "POST" or parts.path != SESSION:
                self.out["nonSessionWrites"] += 1
                self.failures.append("write")
                return route.abort()
            self.out["sessionPosts"] += 1
        if parts.path == SESSION + "/draft-key":
            self.out["draftKeyReads"] += 1
        route.continue_()

    def dialog(self, dialog):
        self.dialogs.append(dialog.type)
        if dialog.type != "beforeunload":
            self.failures.append("unexpected-dialog")
        dialog.accept()

    def button(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def connect(self, key):
        self.button("菜单与对话").click()
        self.page.get_by_placeholder("输入连接密钥").fill(key)
        with self.page.expect_response("**"+SESSION) as issued:
            self.button("连接").click()
        require(issued.value.ok)
        expect(self.button("记一件事")).to_be_visible()
        self.empty_project()

    def empty_project(self):
        require(self.page.evaluate("""async () => {
          for (const [path, field] of [["workspaces","workspaces"], ["deliberations","items"]]) {
            const res = await fetch("/api/stage-e/" + path, {cache:"no-store"});
            if (!res.ok) return false;
            const rows = (await res.json())[field];
            if (!Array.isArray(rows) || rows.length !== 0) return false;
          }
          return true;
        }"""))
        self.out["emptyProjectChecks"] += 1

    def clean(self):
        # Check values in the page. Never export a storage dump or screenshot.
        visible = self.page.evaluate("""marker => {
          const raw = JSON.stringify([history.state, window.name, location.href, localStorage, sessionStorage]);
          return raw.includes(marker) || decodeURIComponentSafe(raw).includes(marker);
          function decodeURIComponentSafe(value) {
            try {return decodeURIComponent(value)} catch {return value}
          }
        }""", self.marker)
        # This disposable app has no need for a cache or IndexedDB.
        require(self.page.evaluate("async () => !(await indexedDB.databases()).length && !(await caches.keys()).length"))
        if visible or any(self.marker in unquote(cookie["value"]) for cookie in self.page.context.cookies()):
            self.out["plaintextHits"] += 1
        require(not self.out["plaintextHits"] and not self.failures)
        self.out["storageChecks"] += 1

    def snapshot(self):
        # Compare opaque value fingerprints in memory. Never report keys or even their hashes.
        return set(self.page.evaluate("""async () => Promise.all(
          Object.entries(sessionStorage).map(async entry =>
            String(new Uint8Array(await crypto.subtle.digest("SHA-256",
              new TextEncoder().encode(JSON.stringify(entry)))))))"""))

    def saved(self, before):
        changed = self.snapshot() - before
        require(bool(changed) != self.baseline)
        return changed

    def removed(self, changed):
        require(changed.isdisjoint(self.snapshot()))
        self.out["removalChecks"] += bool(changed)

    def open(self, expected=""):
        if not self.field.is_visible():
            self.button("记一件事").click()
        expect(self.field).to_be_editable()
        # Include delayed decryption when asserting that no earlier draft appears.
        if not expected:
            self.page.wait_for_timeout(700)
        expect(self.field).to_have_value(expected)
        self.clean()

    def enter(self, suffix):
        text = "  " + self.marker + " 想法\n" + suffix + " ✨  "
        self.field.fill(text)
        self.page.wait_for_timeout(1100)
        require(self.field.input_value() == text)
        self.clean()
        return text

    def reload(self, *, connected=True, warn=False):
        self.dialogs.clear()
        self.page.reload()
        if warn:
            require(self.dialogs == ["beforeunload"])
        if connected:
            expect(self.page.locator(".wish-welcome").or_(self.field).first).to_be_visible()
            self.empty_project()
        else:
            expect(self.button("连接本机工作台")).to_be_visible()
            expect(self.field).to_have_count(0)
        self.clean()

    def run(self, key):
        self.step("connect")
        self.connect(key)
        self.step("same-tab")
        self.open()
        blank = self.snapshot()
        original = self.enter("第一行之后")
        self.saved(blank)
        self.reload()
        self.open("" if self.baseline else original)
        self.out["restored"] = not self.baseline
        if self.baseline:
            self.field.fill(original)
        self.field.press("Control+End")
        self.page.keyboard.insert_text("继续")
        self.page.wait_for_timeout(1100)
        self.clean()
        self.reload()
        self.open("" if self.baseline else original+"继续")
        self.step("clear")
        if self.baseline:
            self.enter("清空")
        saved = self.saved(blank)
        self.button("清空").click()
        expect(self.field).to_have_value("")
        self.page.wait_for_timeout(150)
        self.removed(saved)
        self.reload()
        self.open()
        self.step("hide-preview")
        blank = self.snapshot()
        self.enter("先普通")
        saved = self.saved(blank)
        self.page.get_by_role("checkbox", name="仅讨论，隐藏列表预览").check()
        self.enter("切换后")
        self.removed(saved)
        require(not (self.snapshot() - blank))
        self.reload(warn=True)
        self.open()
        self.step("disconnect")
        blank = self.snapshot()
        self.enter("主动断开")
        saved = self.saved(blank)
        self.button("取消").click()
        self.button("菜单与对话").click()
        with self.page.expect_response("**"+SESSION) as ended:
            self.button("断开连接").click()
        self.out["endStatus"] = ended.value.status
        require(ended.value.ok)
        self.step("reconnect")
        self.page.wait_for_timeout(200)
        self.removed(saved)
        self.reload(connected=False)
        self.connect(key)
        self.open()
        self.step("expired-session")
        blank = self.snapshot()
        self.enter("会话失效")
        self.saved(blank)
        # Revoke the actual cookie through the public API, without UI-side disconnect cleanup.
        require(self.page.evaluate("""async () => {
          const r = await fetch("/api/stage-e/session",{method:"POST",
            headers:{"Content-Type":"application/json"},body:JSON.stringify({end:true})});
          return r.ok && (await fetch("/api/stage-e/workspaces",{cache:"no-store"})).status === 403;
        }"""))
        self.reload(connected=False)
        self.connect(key)
        self.open()
        self.step("switch-project")
        blank = self.snapshot()
        self.enter("隔离第二个项目")
        self.saved(blank)

    def second(self, url, key):
        require(urlsplit(url).netloc == self.origin)
        self.reload(connected=False)
        self.connect(key)
        self.open()
        self.empty_project()
        self.step("quota")
        # Fill only this tab's session storage using the browser's real quota.
        require(self.page.evaluate("""() => {
          for (let size = 8388608; size >= 1; size >>= 1) {
            try {sessionStorage.setItem("quota-"+size, "x".repeat(size))}
            catch (e) {if (e.name !== "QuotaExceededError") throw e}
          }
          try {sessionStorage.setItem("quota-check", "x".repeat(512)); return false}
          catch (e) {return e.name === "QuotaExceededError"}
        }"""))
        self.enter("存储空间不足")
        self.field.click()
        self.reload(warn=True)
        self.open()
        self.step("complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--baseline", action="store_true", help="expect the old build to lose ordinary drafts")
    args = parser.parse_args()
    report = dict(step="setup", draftRequests=0, nonSessionWrites=0, sessionPosts=0, draftKeyReads=0, removalChecks=0,
                  plaintextHits=0, emptyProjectChecks=0, storageChecks=0, baseline=args.baseline)
    try:
        report["archive"] = sha256(args.archive.read_bytes()).hexdigest()
        with TemporaryDirectory() as tmp, sync_playwright() as pw:
            first, second = Path(tmp)/"first", Path(tmp)/"second"
            with ZipFile(args.archive) as kit:
                for root in (first, second):
                    kit.extractall(root)
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
            report["chromium"] = browser.version
            context = browser.new_context(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True,
                                          service_workers="block")
            with serve(first, "/usr/bin/python3") as (url, key):
                check = Exercise(context, url, report, args.baseline)
                check.run(key)
            with serve(second, "/usr/bin/python3", options=("--port", str(urlsplit(url).port))) as (other, fresh):
                check.second(other, fresh)
                context.close()
                require(not check.failures and (args.baseline or report["draftKeyReads"] > 0))
            browser.close()
        report["passed"] = True
    except Exception as exc:
        import traceback
        lines = [item.lineno for item in traceback.extract_tb(exc.__traceback__) if item.filename == __file__]
        report.update(passed=False, error=type(exc).__name__, lines=lines)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
