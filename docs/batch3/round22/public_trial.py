"""Send an already public regression once into an explicitly supplied disposable Linux kit."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"scripts"))
from test_zhan_local_kit import connect


def run(scene, number):
    if not __debug__:
        raise SystemExit("Enable assertions")
    assert scene.is_absolute() and number in range(3,24)
    work = scene/"work"
    assert json.loads((work/"authority.json").read_bytes())["rehearsal"] is True
    assert not list((work/"goals").glob("g-*"))
    key=json.loads((work/".owner").read_bytes())
    url, = set(re.findall(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html", scene.with_suffix(".log").read_text()))
    wish = (Path(__file__).resolve().parent.parent/"round22-audit"/f"blind{number}"/"wish.txt").read_bytes()
    status=json.loads((Path(__file__).parent/"progress/status.json").read_bytes())
    checksum = next(r["wish"] for r in status["attempts"] if r["id"]==number)
    assert sha256(wish).hexdigest()==checksum
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            page,blocked=connect(browser,url,key,390)
            posts=[]
            page.on("request", lambda r:posts.append(urlsplit(r.url).path) if r.method=="POST" else None)
            page.get_by_role("button",name="说说我的想法",exact=True).click()
            field=page.locator("textarea:visible")
            field.fill(wish.decode())
            expect(field).to_have_value(wish.decode())
            with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path.endswith("/goals"),
                                      timeout=45000) as future:
                (scene/"submit-once").touch(exist_ok=False)
                page.get_by_role("button",name="交给绽",exact=True).click()
            reply=future.value
            assert reply.ok and not blocked
            assert len([p for p in posts if p.endswith("/goals")])==1, posts
            assert wish.decode() in json.dumps(reply.request.post_data_json,ensure_ascii=False)
            goal, = (work/"goals").glob("g-*")
            assert re.fullmatch(r"g-[0-9a-f]{10}",goal.name) and not (goal/"acceptance.json").exists()
            print(json.dumps(dict(chromium=browser.version,id=goal.name,number=number,sha256=checksum,
                                   status=reply.status,posts=[p.split("/")[-1] for p in posts],outside=0)))
        finally:
            browser.close()


if __name__=="__main__":
    os.umask(0o077)
    run(Path(sys.argv[1]).resolve(),int(sys.argv[2]))
