"""Two V9 viewers request the same actual, signed delivery at once. No approval."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from threading import Barrier
from time import monotonic
from urllib.parse import urlsplit

from delivery import connect, digest, expect, sync_playwright

GOAL="g-af8b578604"
TRIAL="ba89bfdca86281548b4d930d5a5335c5b508cfa4d4c360e85ca980c0e0b288bd"


def read(p):
    return json.loads(p.read_bytes())


def exercise(d, out):
    work=d/"work"
    url=(d/"server.log").read_text().split()[0]
    assert urlsplit(url).hostname=="127.0.0.1" and urlsplit(url).scheme=="http"
    assert read(work/"authority.json")["rehearsal"] is True
    target=work/"goals"/GOAL
    assert read(target/"trial-2.json")==TRIAL
    request=work/"private/trial-requests"/(TRIAL+".json")
    assert digest(request.read_bytes())==TRIAL
    capsule=read(target/"meta.json")["capsule"]["integrity"]
    selected=dict(capsuleSha256=capsule,trial=TRIAL)
    frozen=read(d/"export390/result.json")
    assert frozen["trial"]==TRIAL and frozen["restored"]
    expected=frozen["files"]["changes.zip"]
    path="/api/stage-e/workspaces/"+GOAL+"/archive"
    ready=Barrier(2,timeout=70)
    out.mkdir(mode=0o700)
    watched = [*target.glob("*.json"), *target.glob("proposal-*-*/*.json"),
               *work.glob("private/trial-requests/*"),*work.glob("private/review-requests/*")]
    hashes={p:digest(p.read_bytes()) for p in watched}
    def visit(width):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium")
            try:
                page,blocked=connect(browser,url,read(work/".owner"),width)
                page.set_default_timeout(60000)
                writes,errors,downloads=[],[],[]
                def restrict(route):
                    r=route.request
                    if r.method=="GET":
                        return route.fallback()
                    if (not writes and r.method=="POST" and urlsplit(r.url).path==path
                            and r.post_data_json==selected):
                        writes.append(path)
                        return route.fallback()
                    errors.append("unexpected write")
                    return route.abort()
                page.route("**/*",restrict)
                page.on("pageerror",lambda _:errors.append("javascript"))
                page.on("dialog",lambda dialog:dialog.dismiss())
                page.on("download",lambda download:downloads.append(download))
                card=page.locator('[data-card-id="live-ws-'+GOAL+'"]').first
                card.click()
                expect(card.locator(".card-title")).to_be_visible(timeout=20000)
                card.dblclick()
                box=page.get_by_role("dialog",name="详情")
                expect(box).to_contain_text(read(request)["original"],timeout=30000)
                button=box.get_by_role("button",name="下载修改前后文件")
                button.scroll_into_view_if_needed()
                ready.wait()
                start=monotonic()
                with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path==path) as event:
                    button.click()
                status=event.value.status
                sha=None
                if status==200:
                    if not downloads:
                        page.wait_for_event("download",timeout=10000)
                    item,=downloads
                    sha=digest(item.path().read_bytes())
                    assert sha==expected
                else:
                    assert status==409
                    expect(box).to_contain_text("无法核对",timeout=5000)
                    assert not downloads
                elapsed=round((monotonic()-start)*1000)
                page.screenshot(path=out/(str(width)+".png"))
                assert writes==[path] and not errors and not blocked
                return dict(width=width,status=status,sha256=sha,elapsedMs=elapsed,
                            browser=browser.version,posts=1,outside=len(blocked))
            finally:
                browser.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        data=list(pool.map(visit,(390,1366)))
    assert all(digest(p.read_bytes())==s for p,s in hashes.items())
    assert not (target/"acceptance.json").exists()
    report=dict(goal=GOAL,trial=TRIAL,unchanged=len(hashes),results=data,accepted=False)
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print(data)
    assert all(item["status"]==200 for item in data)


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Use normal mode with assertions enabled.")
    os.umask(0o077)
    exercise(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
