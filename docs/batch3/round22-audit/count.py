"""V9 live character balance. Run on a clean zhan-local kit at 390 and 1366 pixels."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory


from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_zhan_local_kit import connect, serve

LIMIT = 1024  # Stable browser: 1024 enabled and 1025 disabled, including a single 🙂.
LEFT = r"(?:剩(?:下|余)?|还可(?:以)?(?:输入|写)|可再(?:输入|写)|还(?:能|可以)(?:输入|写))"
OVER = r"(?:超(?:过|出|限|了)?|多(?:了|写)|需(?:要)?删(?:除|减)?)"


def check(browser, url, key, width):
    page, blocked = connect(browser, url, key, width)
    page.get_by_role("button", name="说说我的想法", exact=True).click()
    box = page.locator("textarea:visible")
    buttons = [page.get_by_role("button", name=s, exact=True) for s in ("仅讨论", "交给绽")]
    failures = []

    def observe(value):
        expect(box).to_have_value(value)
        n = len(value)
        over = n > LIMIT
        count = abs(LIMIT - n)
        number = rf"(?<![0-9]){count}(?![0-9])"
        label = OVER if over else LEFT
        pattern = re.compile(label + r"[^0-9\n]{0,10}" + number)
        page.wait_for_timeout(300)
        lines = page.locator("body").inner_text().splitlines()
        hints = [line for line in lines if re.search(r"[0-9]", line) and line != "0 项"]
        visible = any(pattern.search(line) for line in lines)
        if visible:
            # Require visible text on screen, not hidden markup or a title attribute.
            candidates = page.get_by_text(pattern)
            visible = any(e.is_visible() and e.evaluate(
                "e => {const r=e.getBoundingClientRect(); return r.top>=0 && r.bottom<=innerHeight "
                "&& r.left>=0 && r.right<=innerWidth}") for e in candidates.all())
        states = [button.is_enabled() for button in buttons]
        ok = visible and states == [0 < n <= LIMIT] * 2
        print("PASS" if ok else "FAIL", n, "code points", value.count("🙂"), "emoji",
              "expect", "over" if over else "left", count, "enabled", states, "numeric hints", hints)
        if not ok:
            failures.append(n)

    box.fill("想")
    observe("想")
    page.keyboard.insert_text("🙂")
    observe("想🙂")
    prefix = "想" * (LIMIT - 1)
    box.fill(prefix)
    observe(prefix)
    page.keyboard.insert_text("🙂")
    observe(prefix + "🙂")
    page.keyboard.insert_text("了")
    observe(prefix + "🙂了")
    page.keyboard.insert_text("🙂")
    observe(prefix + "🙂了🙂")
    box.press("Backspace")
    box.press("Backspace")
    observe(prefix + "🙂")
    box.fill("换个想法")
    observe("换个想法")
    box.fill("")
    assert not any(button.is_enabled() for button in buttons)
    assert not blocked
    page.close()
    assert not failures, ("Live remaining/excess count or existing submit state failed", failures)


def run(kit, width):
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root = Path(tmp).resolve()
        os.environ["TMPDIR"] = str(root)
        shutil.copytree(kit, root / "zhan-local")
        manifest = (root / "zhan-local/manifest.json").read_bytes()
        print("Revision", json.loads(manifest)["revision"], "manifest SHA256", sha256(manifest).hexdigest())
        with sync_playwright() as pw, serve(root, sys.executable) as (url, key):
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
            print("Chromium", browser.version, "viewport", width, 844)
            try:
                check(browser, url, key, width)
            finally:
                browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not use -O")
    run(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1366)
