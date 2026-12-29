"""Read the standalone file in an isolated Chromium context. No web access."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def check(html, capture=None):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            for w in (320,390,1366):
                page = browser.new_page(viewport={"width":w, "height":900})
                blocked,errors = [],[]
                def intercept(route):
                    blocked.append(route.request.url[:24])
                    route.abort()
                page.route("http://**/*",intercept)
                page.route("https://**/*",intercept)
                address = "http://127.0.0.1/status.html"
                page.route(address,lambda r:r.fulfill(content_type="text/html; charset=utf-8",body=html.read_bytes()))
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(address, wait_until="load")
                assert page.title().startswith("绽")
                assert page.locator("img").evaluate_all("a => a.length===32 && a.every(i=>i.complete && i.naturalWidth>0)")
                if capture:
                    capture.mkdir(exist_ok=True)
                    page.screenshot(path=str(capture/(str(w)+".png")))
                for link in page.locator("nav a").all():
                    link.click()
                    assert page.url.endswith(link.get_attribute("href"))
                for item in page.locator("details summary").all():
                    if not item.evaluate("el=>el.parentElement.open"):
                        item.click()
                assert page.locator("details[open]").count()==15
                assert page.locator("li").count()==10
                rows=page.locator("#cases tbody tr").count()
                assert rows>=18 and page.locator("#orders tbody tr").count()==4
                assert page.locator(".scores").inner_text().find("/ "+str(rows))>=0
                excess = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert not blocked and not errors and excess==0,(w,excess,blocked,errors)
                print(browser.version,w,"rows",rows,"all sections opened, all images loaded, outside=0, overflow=0")
                page.close()
        finally:
            browser.close()


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Run with assertions.")
    check(Path(sys.argv[1]),Path(sys.argv[2]) if len(sys.argv)>2 else None)
