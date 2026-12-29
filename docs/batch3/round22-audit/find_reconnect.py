"""Supplement the untouched find.py: wait for saving, reconnect and reread persisted choices."""
from pathlib import Path
from urllib.parse import urlsplit
import json
import sys
import find


def reopen(browser, url, key, width):
    page, blocked = find.connect(browser, url, key, width)
    find.expect(page.get_by_text(find.IDEA, exact=True).first).to_be_visible()
    drawer = find.menu(page)
    with page.expect_response(lambda r: r.request.method == "GET" and r.status == 200
                               and "/api/stage-e/deliberations/" in urlsplit(r.url).path) as reply:
        drawer.get_by_text(find.NEEDLE, exact=False).first.click()
    detail = reply.value.json()
    assert detail["original"] == find.IDEA and not blocked
    return page, blocked, detail


def exercise(browser, url, key, width):
    creator, blocked = find.connect(browser, url, key, width)
    find.seed(creator)
    assert not blocked
    creator.context.close()
    page, blocked, first = reopen(browser, url, key, width)
    assert first["options"] == [find.BEFORE]
    with page.expect_response(lambda r: r.request.method == "POST" and r.status == 200
                               and urlsplit(r.url).path.endswith("/events")) as saved:
        find.option(page, find.AFTER)
    both = [find.BEFORE, find.AFTER]
    assert saved.value.json()["options"] == both
    find.expect(page.locator("textarea:visible")).to_have_count(0)
    assert not blocked
    page.context.close()
    fresh, blocked, final = reopen(browser, url, key, width)
    assert final["id"] == first["id"] and final["options"] == both
    assert final["revision"] == first["revision"] + 1
    find.expect(fresh.locator("textarea:visible")).to_have_count(0)
    for value in both:
        find.expect(fresh.get_by_text(value, exact=True).first).to_be_visible()
    assert not blocked
    print("PASS fresh context after second save. Same discussion, revision", first["revision"],
          "to", final["revision"], "visible choices", both)
    fresh.context.close()


if __name__ == "__main__" and __debug__:
    kit = Path(sys.argv[1])
    proof = json.loads(Path(sys.argv[2]).read_bytes())
    assert find.sha256((kit.parent / "test.zip").read_bytes()).hexdigest() == proof["zipSHA256"]
    assert find.sha256((kit / "manifest.json").read_bytes()).hexdigest() in proof["rawLogs"]["390.log"]
    find.check = exercise
    for size in (390, 1366):
        find.run(kit, size)
