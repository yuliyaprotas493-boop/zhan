"""Inspect real V9 delivery checkpoints, never send a signing, review, or owner action."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"scripts"))
from test_zhan_local_kit import connect, serve


def inspect(browser, url, owner, width, out, mode):
    page,blocked=connect(browser,url,owner,width)
    errors,writes=[],[]
    page.set_default_timeout(18000)
    page.on("pageerror",lambda _:errors.append("page"))
    page.on("dialog",lambda dialog:dialog.dismiss())
    def limit(route):
        r=route.request
        if r.method in ("GET","HEAD"):
            return route.fallback()
        if mode=="fresh" and r.method=="POST" and r.post_data_json.get("text")=="查找内容相同的文件":
            path = urlsplit(r.url).path
            if not writes and path=="/api/stage-e/intent-preview":
                writes.append("preview")
                return route.fallback()
            if writes==["preview"] and path=="/api/stage-e/goals":
                writes.append("goal")
                return route.fallback()
        print("unexpected method",r.method,urlsplit(r.url).path.split("/")[-1])
        blocked.append(True)
        return route.abort()
    page.route("**/*",limit)
    button=lambda name:page.get_by_role("button",name=name,exact=True).first
    if mode=="fresh":
        page.get_by_label("记一件事").click()
        page.locator(".input-sheet textarea").fill("查找内容相同的文件")
        with page.expect_response(lambda r:r.url.endswith("/goals") and r.request.method=="POST",timeout=35000) as sent:
            button("开始办理").click()
        job=sent.value.json()
        assert sent.value.status==200 and job["projectDelivery"]["progress"]["done"]==2
    card=page.locator('[data-card-id^="live-ws-"]').first
    card.wait_for()
    if mode!="fresh":
        card.click()
    label={"fresh":"40%","reopen":"40%","delivery":"100%","blocked":None}[mode]
    if label:
        expect(page.locator(".order-progress strong")).to_have_text("交付进度 "+label,timeout=24000)
    if mode in ("fresh","reopen"):
        expect(page.locator(".order-progress")).to_contain_text("停在待审")
    if mode=="blocked":
        expect(page.locator(".order-progress")).to_contain_text(re.compile("停止|未能|退回|中断"))
        expect(page.locator(".order-progress strong")).to_have_count(0)
    page.screenshot(path=out/("tasks-"+mode+"-"+str(width)+".png"))
    if mode in ("fresh","reopen"):
        button("查看办理进度").click()
    else:
        button("查看交付" if mode=="delivery" else "查看分工与进度").click()
    sheet=page.get_by_role("dialog",name="详情")
    expect(sheet).to_be_visible()
    if label:
        details=sheet.locator(".delivery-stages")
        expect(details).to_contain_text(label)
        details.locator("summary").click()
        expect(details.locator("li")).to_have_count(5)
        done=sum("已完成" in s for s in details.locator("li").all_inner_texts())
        assert done==(5 if mode=="delivery" else 2)
        assert details.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    else:
        expect(sheet.locator(".delivery-stages")).to_have_count(0)
    if mode=="delivery":
        expect(button("演练签收")).to_be_visible()
    else:
        expect(button("演练签收")).to_have_count(0)
    page.screenshot(path=out/("detail-"+mode+"-"+str(width)+".png"))
    assert not errors and not blocked and writes==(["preview","goal"] if mode=="fresh" else [])
    print(browser.version,mode,width,label,writes,"outside",len(blocked))
    page.close()


def main():
    args=argparse.ArgumentParser()
    args.add_argument("mode",choices=["kit","delivery","blocked"])
    args.add_argument("source",type=Path)
    args.add_argument("out",type=Path)
    o=args.parse_args()
    o.out.mkdir(mode=0o700,parents=True)
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            if o.mode=="kit":
                with TemporaryDirectory() as d:
                    root=Path(d)
                    shutil.copytree(o.source,root/"zhan-local")
                    for i,w in enumerate((390,320,1366)):
                        with serve(root,sys.executable) as (url,owner):
                            inspect(b,url,owner,w,o.out,"fresh" if i==0 else "reopen")
            else:
                url=(o.source/"server.log").read_text().split()[0]
                assert re.fullmatch(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html",url)
                work=o.source/"work"
                assert json.loads((work/"authority.json").read_bytes())["rehearsal"] is True
                owner=json.loads((work/".owner").read_bytes())
                for w in (390,320,1366):
                    inspect(b,url,owner,w,o.out,o.mode)
                assert not list(work.glob("goals/*/acceptance.json"))
        finally:
            b.close()


if __name__=="__main__":
    assert __debug__
    os.umask(0o077)
    main()
