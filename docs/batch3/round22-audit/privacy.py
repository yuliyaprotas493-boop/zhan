"""Additional independent checks for a withdrawn idea and revoking discussion access."""
import sys
from find import (Path, TemporaryDirectory, os, shutil, sync_playwright, serve, connect,
                  click, expect, seed, menu, OTHER, IDEA, NEEDLE, BEFORE)


def exercise(browser, work, url, key, width):
    creator, first = connect(browser, url, key, width)
    seed(creator)
    watcher, watched = connect(browser, url, key, width)
    live = menu(watcher)
    live.get_by_role("searchbox").fill("旧书")
    expect(live.get_by_text("旧书", exact=False).first).to_be_visible()
    click(creator, "撤回讨论")
    click(creator, "确认撤回讨论")
    watcher.wait_for_timeout(6500)
    live_stale = "旧书" in live.inner_text()
    print("Already open menu 6.5 seconds after withdrawal on another page, old match visible:", live_stale)
    if live_stale:
        print("Open drawer text", live.inner_text().splitlines()[:7])
    assert not watched
    watcher.close()
    assert not first
    creator.close()
    page, blocked = connect(browser, url, key, width)
    expect(page.get_by_text(IDEA, exact=True).first).to_be_visible()
    drawer = menu(page)
    search = drawer.get_by_role("searchbox")
    expect(drawer.get_by_text(NEEDLE, exact=False).first).to_be_visible()
    search.fill("旧书")
    page.wait_for_timeout(600)
    assert "旧书" not in drawer.inner_text()
    print("Withdrawn idea absent from menu search, page shows withdrawn title:", OTHER in page.locator("body").inner_text())
    search.fill(NEEDLE)
    expect(drawer.get_by_text(NEEDLE, exact=False).first).to_be_visible()
    print("Active result before revocation:", drawer.get_by_text(NEEDLE, exact=False).first.inner_text())
    (work / "DELIBERATIONS_REVOKED").touch(exist_ok=False)
    page.wait_for_timeout(6500)
    body = page.locator("body").inner_text()
    assert key not in body
    print("6.5 seconds after discussion revocation:", body[:340].splitlines())
    assert all(word not in body for word in (IDEA, OTHER, BEFORE))
    if search.is_visible() and search.is_enabled():
        search.fill("石桥")
        search.fill(NEEDLE)
        page.wait_for_timeout(600)
        assert NEEDLE not in drawer.inner_text()
        print("Retyping the same fragment did not restore revoked results")
    assert not blocked
    page.close()
    assert not live_stale, 'withdrawal left a stale result on the already open page'


def run(kit, width):
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root = Path(tmp).resolve()
        os.environ["TMPDIR"] = str(root)
        shutil.copytree(kit, root / "zhan-local")
        with sync_playwright() as pw, serve(root, sys.executable) as (url, key):
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
            print("Chromium", browser.version, "width", width)
            try:
                exercise(browser, root / "demo/work", url, key, width)
            finally:
                browser.close()


if __name__ == "__main__" and __debug__:
    run(Path(sys.argv[1]), int(sys.argv[2]))
