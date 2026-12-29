"""Browser acceptance only for the designated isolated rehearsals. Never accept a formal order."""
import json
import os
import re
import sys
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from delivery import connect, expect, sync_playwright, compare

CASES = {"g-e73f1e7a4d":("86e381aa8597",390), "g-65d37f4658":("d666bbd7915f",1366)}
MENTOR = "g-c8155ce4f6"
SOURCE = "5827061f6592b066d41e38e1b73fae6809794eb4f0516d7ba322774ccabf15fa"
ORIGINAL = "我写愿望时总是到最后才发现太长。能不能边写边告诉我还剩多少字？超过上限也告诉我超了多少。像🙂这样的表情按一个字算。"
CONFIRM = "只记录本地演练签收，不代表正式验收。继续吗？"


def read(file):
    return json.loads(file.read_bytes())


def identity(work, gid):
    assert read(work/"authority.json")["rehearsal"] is True
    if gid == MENTOR:
        prefix = SOURCE
        assert work.parent.name == "mentor"
    else:
        assert set(p.name for p in (work/"goals").glob("g-*")) == set(CASES)
        prefix = CASES[gid][0]
    folder = work/"goals"/gid
    trial = read(folder/"trial-1.json")
    assert trial.startswith(prefix) and re.fullmatch("[0-9a-f]{64}",trial)
    path = work/"private/trial-requests"/(trial+".json")
    assert sha256(path.read_bytes()).hexdigest() == trial
    request = read(path)
    meta = read(folder/"meta.json")
    report = read(folder/"verification-report.json")
    assert request["original"] == meta["text"] and request["goal"] == meta["goalId"] == gid
    if gid == MENTOR:
        assert request["original"] == ORIGINAL
    assert meta["status"] == "completed" and report["verdict"] == "PASS"
    assert report["task_passed"] and report["integrity_passed"]
    assert report["verifiedCapsule"] == meta["capsule"]["integrity"]
    return request, report["verifiedCapsule"]


def test(browser,d,gid,mode):
    work = d/"work"
    key = read(work/".owner")
    folder = work/"goals"/gid
    receipt = folder/"acceptance.json"
    request, capsule = identity(work,gid)
    width = 390 if gid == MENTOR else CASES[gid][1]
    dest = d/(mode+"-"+str(width))
    dest.mkdir(mode=0o700,exist_ok=True)
    url = (d/"server.log").read_text().split()[0]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html",url)
    page,blocked = connect(browser,url,key,width)
    prefix = "/api/stage-e/workspaces/"+gid
    writes, responses, dialogs, errors = [], [], [], []
    def guard(route):
        req = route.request
        path = urlsplit(req.url).path
        if req.method == "POST" and not writes and mode == "record" and path == prefix+"/accept":
            assert req.post_data_json == {"capsuleSha256":capsule}
        elif req.method == "POST" and not writes and mode == "before" and path == prefix+"/archive":
            pass
        else:
            errors.append("unexpected write")
            return route.abort()
        writes.append(path)
        return route.fallback()
    page.route("**/api/stage-e/workspaces/*/accept",guard)
    page.route("**/api/stage-e/workspaces/*/archive",guard)
    def confirm(dialog):
        if (mode == "record" and not dialogs and dialog.type=="confirm"
                and dialog.message==CONFIRM and not receipt.exists() and identity(work,gid)==(request,capsule)):
            dialogs.append(dialog.message)
            dialog.accept()
        else:
            errors.append("unexpected dialog")
            dialog.dismiss()
    page.on("dialog",confirm)
    page.on("pageerror",lambda _:errors.append("javascript"))
    def response(r):
        if r.request.method == "POST" or r.status >= 400:
            responses.append([urlsplit(r.url).path,r.status])
    page.on("response",response)
    def button(title):
        return page.get_by_role("button",name=title,exact=True).first
    result = dict(goal=gid,width=width,version=browser.version,mode=mode,original=request["original"],capsule=capsule)
    try:
        card = page.locator('[data-card-id="live-ws-'+gid+'"]').first
        card.click()
        expect(card.locator(".card-title")).to_be_visible()
        if mode == "reopen" or gid == MENTOR:
            assert receipt.exists() == (mode == "reopen")
            card.dblclick()
        else:
            assert not receipt.exists()
            button("查看交付").click()
        panel = page.get_by_role("dialog",name="详情")
        expect(panel).to_contain_text(request["original"])
        expect(panel).to_contain_text("本地演练，仅在本工作区记录。")
        assert button("签收本次交付").count()==0
        expect(button("下载修改前后文件")).to_be_visible()
        if mode=="before":
            expect(button("演练签收")).to_be_visible()
            for name,title in [("changes.zip","下载修改前后文件"),("forward.patch","下载修改补丁"),
                               ("reverse.patch","下载回退补丁")]:
                if name=="forward.patch":
                    page.get_by_text("使用 Git 补丁",exact=True).first.click()
                with page.expect_download(timeout=25000) as data:
                    button(title).click()
                data.value.save_as(dest/name)
            result.update(compare(d,request,dest))
            assert not receipt.exists() and not dialogs
            assert writes == [prefix+"/archive"]
        else:
            if mode=="record":
                button("演练签收").click(timeout=20000)
                assert dialogs == [CONFIRM]
                assert writes == [prefix+"/accept"]
            else:
                assert not dialogs and not writes
            expect(panel).to_contain_text("演练已签收",timeout=30000)
            expect(button("演练签收")).to_have_count(0)
            record = read(receipt)
            binding = record["binding"]
            assert binding["rehearsal"] is True and binding["goal"] == gid and binding["capsule"] == capsule
            assert record["pending"] is False
            saved,authors = record["experience"],record["authorExperience"]
            assert saved and authors and not saved.keys() & authors.keys()
            expect(panel).to_contain_text(f"保留了 {len(saved)+len(authors)} 条经验记录。")
            panel.get_by_text("演练已签收",exact=False).last.scroll_into_view_if_needed()
            result.update(execution=len(saved),author=len(authors),receipt=sha256(receipt.read_bytes()).hexdigest())
        page.screenshot(path=dest/"result.png")
        assert not blocked and not errors and responses==[[p,200] for p in writes]
        result.update(outside=len(blocked),requests=responses,confirmed=len(dialogs))
        (dest/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        print(gid,mode,"OK",result.get("execution"),result.get("author"),responses)
    except Exception:
        page.screenshot(path=dest/"error.png")
        print(page.locator("body").inner_text()[-850:].replace(key,"[private]"),responses,errors,len(blocked))
        raise
    finally:
        page.close()


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Use normal mode with assertions enabled.")
    os.umask(0o077)
    d,mode = Path(sys.argv[1]).resolve(),sys.argv[2]
    assert mode in {"before","record","reopen"}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            for gid in sys.argv[3:] or CASES:
                test(browser,d,gid,mode)
        finally:
            browser.close()
