"""Opt in/out for the synthetic, already-accepted rehearsal only. Never submit new work or sign."""
from pathlib import Path
import json
import os
import sys
from urllib.parse import urlsplit

from rehearsal import identity, read, connect, expect, sync_playwright, MENTOR

GOAL = "g-65d37f4658"
LABELS = {"available":"还没有允许复用。","waiting":"已送独立审查，尚不能复用。",
          "enabled":"已通过独立审查，允许复用。","disabled":"已停止复用，以后派工时不再参考。"}


def exercise(d, before, after, goal=GOAL):
    assert goal in {GOAL, MENTOR}
    work=d/"work"
    folder=work/"goals"/goal
    acceptance=read(folder/"acceptance.json")
    assert acceptance["binding"]["rehearsal"] is True and not acceptance["pending"]
    req,capsule=identity(work, goal)
    assert acceptance["binding"]["capsule"]==capsule
    url=(d/"server.log").read_text().split()[0]
    assert urlsplit(url).hostname=="127.0.0.1" and urlsplit(url).scheme=="http"
    key=read(work/".owner")
    path="/api/stage-e/workspaces/"+goal+"/learning"
    mode=None if before==after else ("stop" if after=="disabled" else "allow")
    out=d/("reuse-"+before+"-"+after)
    out.mkdir(mode=0o700,exist_ok=True)
    posts=[]
    errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium")
        page,blocked=connect(browser,url,key,390)
        page.set_default_timeout(24000)
        def gate(r):
            if r.request.method=="GET":
                return r.fallback()
            if not posts and mode and r.request.method=="POST" and urlsplit(r.request.url).path==path:
                payload=r.request.post_data_json
                if (payload.get("action")==mode and payload.get("capsuleSha256")==capsule and
                        set(payload)=={"action","capsuleSha256","revision"}):
                    posts.append(payload)
                    return r.fallback()
            errors.append("unexpected write")
            return r.abort()
        page.route("**/*",gate)
        page.on("dialog",lambda d:d.dismiss())
        page.on("pageerror",lambda _:errors.append("JavaScript error"))
        try:
            card=page.locator('[data-card-id="live-ws-'+goal+'"]').first
            card.click()
            expect(card.locator(".card-title")).to_be_visible(timeout=20000)
            card.dblclick()
            panel=page.get_by_role("dialog",name="详情")
            expect(panel).to_contain_text(req["original"],timeout=20000)
            expect(panel).to_contain_text("演练已签收",timeout=20000)
            expect(panel).to_contain_text(LABELS[before],timeout=12000)
            if mode:
                with page.expect_response(lambda r:urlsplit(r.url).path==path and r.request.method=="POST") as s:
                    panel.get_by_role("button",name="停止复用" if mode=="stop" else "允许复用并送独审",exact=True).click()
                assert s.value.status==200,s.value.status
                v=s.value.json()
                assert v["id"]==goal and v["capsuleIntegrity"]==capsule
                assert v["projectDelivery"]["learning"]["status"]==after
                assert v["projectDelivery"]["learning"]["revision"]!=posts[0]["revision"]
            expect(panel).to_contain_text(LABELS[after],timeout=20000)
            panel.get_by_text("下次能否参考？",exact=True).scroll_into_view_if_needed()
            page.screenshot(path=out/"screen.png")
            assert not blocked and not errors and len(posts)==int(bool(mode))
            assert acceptance==read(folder/"acceptance.json")
            data=dict(goal=goal,capsule=capsule,before=before,after=after,posts=posts,
                      outside=len(blocked),errors=errors,browser=browser.version,width=390)
            (out/"result.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
            print("OK",before,after,len(posts),"owner receipt unchanged")
        except Exception:
            print(errors,len(blocked),len(posts))
            print(page.locator("body").inner_text()[-670:].replace(key,"[private]"))
            page.screenshot(path=out/"error.png")
            raise
        finally:
            browser.close()


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    os.umask(0o077)
    exercise(Path(sys.argv[1]).resolve(),sys.argv[2],sys.argv[3],*sys.argv[4:])
