"""Explicitly recheck one frozen rehearsal in V9. Never claim, authorize or accept."""
from pathlib import Path
from urllib.parse import urlsplit
import json
import os
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from delivery import connect, digest, expect, sync_playwright

GID = "g-b515234bf9"
FAILED = "c63bb2140180bececba9bd724b5a934ec8a1a43ec7240a9a187eccf94bd72ec4"


def read(p):
    return json.loads(p.read_bytes())


def run(d):
    goal = d/"work/goals"/GID
    url = (d/"server.log").read_text().split()[0]
    assert urlsplit(url).hostname=="127.0.0.1" and urlsplit(url).scheme=="http"
    assert read(d/"work/authority.json")["rehearsal"] is True
    assert digest((d/"authorization-failed.json").read_bytes())==FAILED
    path = goal/"verification-report.json"
    meta = read(goal/"meta.json")
    cap = meta["capsule"]["integrity"]
    assert not (goal/"acceptance.json").exists()
    assert digest(path.read_bytes())==FAILED and read(path)["verifiedCapsule"]==cap
    assert read(path)["failing"]==["authorization_boundary"]
    endpoint = "/api/stage-e/workspaces/"+GID+"/verify"
    posts,errors=[],[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium")
        page,blocked=connect(browser,url,read(d/"work/.owner"),390)
        page.set_default_timeout(22000)
        def guard(route):
            r=route.request
            if r.method=="GET":
                return route.fallback()
            if r.method=="POST" and not posts and urlsplit(r.url).path==endpoint and r.post_data_json=={}:
                posts.append(endpoint)
                return route.fallback()
            errors.append("other write")
            return route.abort()
        page.route("**/*",guard)
        page.on("dialog",lambda d:d.dismiss())
        page.on("pageerror",lambda _:errors.append("js error"))
        try:
            card=page.locator('[data-card-id="live-ws-'+GID+'"]').first
            card.click()
            expect(card.locator(".card-title")).to_be_visible()
            card.dblclick()
            panel=page.get_by_role("dialog",name="详情")
            expect(panel).to_contain_text(meta["text"],timeout=20000)
            button=panel.get_by_role("button",name="核验交付",exact=True)
            expect(button).to_be_visible(timeout=20000)
            expect(panel.get_by_role("button",name="演练签收")).to_have_count(0)
            button.scroll_into_view_if_needed()
            page.screenshot(path=d/"before-recheck.png")
            with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path==endpoint) as s:
                button.click()
            assert s.value.status==200 and s.value.json()["verdict"]=="PASS"
            expect(panel.get_by_role("button",name="演练签收")).to_be_visible(timeout=30000)
            page.screenshot(path=d/"after-recheck.png")
            report=read(path)
            assert report["verdict"]=="PASS" and report["verifiedCapsule"]==cap
            assert report["integrity_passed"] and report["task_passed"] and not report["failing"]
            assert posts==[endpoint] and not errors and not blocked
            assert not (goal/"acceptance.json").exists() and read(goal/"meta.json")==meta
            data=dict(before=FAILED,after=digest(path.read_bytes()),requests=posts,ownerAccepted=False,
                      outside=len(blocked),rehearsal=True,browser=browser.version,verified=cap,
                      checks={item["name"]:item["status"] for item in report["checks"]})
            (d/"recheck.json").write_text(json.dumps(data,indent=2)+"\n")
            print(data)
        except Exception:
            page.screenshot(path=d/"recheck-error.png")
            print(posts,errors,len(blocked))
            raise
        finally:
            browser.close()


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Use normal mode with assertions enabled.")
    os.umask(0o077)
    run(Path(sys.argv[1]).resolve())
