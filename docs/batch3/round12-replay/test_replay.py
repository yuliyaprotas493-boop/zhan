"""Local Chromium regression with an in-memory, loopback-only document server."""
import argparse
from base64 import b64decode
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
import build


def serve(document):
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(document.encode())

        def log_message(self, *args):
            pass

    return HTTPServer(("127.0.0.1", 0), Page)


def run(repo, chromium, shots):
    document = build.render(repo)
    evidence = build.collect(repo)
    assert document == build.render(repo)
    assert all(s not in document for s in ("/workspace/", "Bearer ", ".owner", "file://"))
    assert len(evidence["records"]) == 12
    assert all(b"/workspace/" not in b64decode(r["body"]) for r in evidence["records"])
    read = Path.read_bytes

    def different_photo(file):
        raw = read(file)
        return raw + b"changed" if file.name == "delivery.png" else raw

    with patch.object(Path, "read_bytes", different_photo):
        try:
            build.collect(repo)
        except ValueError:
            pass
        else:
            raise AssertionError("unexpected image was accepted")
    with serve(document) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/"
        browser = pw.chromium.launch(executable_path=chromium)
        errors = []
        try:
            for width in (1366, 768, 390, 320):
                page = browser.new_page(viewport={"width":width, "height":844})
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda r: errors.append(r.url) if r.url != url else None)
                page.goto(url)
                if shots:
                    page.screenshot(path=shots / f"replay-{width}.png", full_page=True)
                status = page.locator("#status")
                page.locator("#verify").click()
                expect(status).to_have_attribute("data-result", "pass", timeout=2000)
                with page.expect_download() as download:
                    page.locator("#download").click()
                assert download.value.suggested_filename == "DUPLICATES.json"
                original = repo / "docs/batch3/round12/evidence/browser/DUPLICATES.json"
                assert download.value.path().read_bytes() == original.read_bytes()
                for name in build.SOURCES:
                    expect(page.get_by_text(name, exact=True)).to_be_visible()
                for d in page.locator("#groups summary").all():
                    d.click()
                for raw in set(evidence["sources"].values()):
                    expect(page.locator("pre").filter(has_text=b64decode(raw).decode().strip())).to_be_visible()
                for chapter, tab in ((12, "#order"), (11, "#people")):
                    page.locator(tab).click()
                    assert page.locator("#evidence").is_visible() == (chapter == 12)
                    for i, shot in enumerate(build.PHOTOS[chapter]):
                        page.locator("#steps button").nth(i).click()
                        expect(page.locator("#photo")).to_have_attribute("src",
                            "data:image/png;base64," + evidence["photos"][shot]["bytes"])
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        assert page.locator("#photo").evaluate("(p) => p.naturalWidth === 390 && p.naturalHeight === 844")
                    page.locator("#next").click()
                    expect(page.locator("#steps button").first).to_have_attribute("aria-pressed", "true")
                    page.locator("#open").click()
                    expect(page.locator("dialog")).to_be_visible()
                    page.keyboard.press("Escape")
                page.close()
                print(browser.version, width, "PASS")
            for script, expected in [
                ("data.records[10].sig = data.records[0].sig", "fail"),
                ("data.output = btoa('{}')", "fail"),
                ("data.sources['说明.txt'] = btoa('test')", "fail"),
                ("data.photos.home.bytes = btoa('test')", "fail"),
                ("Object.defineProperty(crypto, 'subtle', {value:undefined})", "unknown"),
            ]:
                page = browser.new_page()
                page.goto(url)
                page.evaluate(script)
                page.locator("#verify").click()
                expect(page.locator("#status")).to_have_attribute("data-result", expected)
                page.close()
            assert not errors, errors
            print("PASS signatures, samples, report, screenshots, unsupported environment")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请在未禁用断言的模式下运行测试")
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    run(args.repo, args.chromium, args.shots)
