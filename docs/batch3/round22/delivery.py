"""Exercise an actual local development delivery from Chromium, never click owner acceptance."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import os
import re
import shutil
import subprocess
import sys

from playwright.sync_api import sync_playwright,expect

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"scripts"))
from test_zhan_local_kit import connect


def digest(data):
    return sha256(data).hexdigest()


def snapshot(root):
    return {p.relative_to(root).as_posix():digest(p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def compare(d, request, output):
    original, = [p for p in (d/"src",d/"samples") if p.is_dir() and not p.is_symlink()]
    before = snapshot(original)
    assert before == request["sources"]
    revised = {name.removeprefix("candidate/"): value for name,value in request["outputs"].items()}
    assert revised.keys() <= before.keys() and all(revised[k] != before[k] for k in revised)
    with ZipFile(output/"changes.zip") as package:
        allowed = {prefix+path for prefix in ("修改前/","修改后/") for path in revised}
        assert sorted(package.namelist())==sorted(allowed|{"如何试用.txt"})
        for name, sha in revised.items():
            assert digest(package.read("修改前/"+name))==before[name]
            assert digest(package.read("修改后/"+name))==sha
    assert (output/"forward.patch").read_bytes()==request["patch"].encode()
    with TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)/"checkout"
        shutil.copytree(original,root)
        for op, expected in [("forward",{**before,**revised}), ("reverse",before)]:
            patch = str((output/(op+".patch")).resolve())
            for flags in (["--check"],[]):
                subprocess.run(["git","apply",*flags,patch],cwd=root,check=True)
            assert snapshot(root)==expected
    assert snapshot(original)==before
    return dict(changed=sorted(revised),originals=len(before),restored=True,files={
        name:digest((output/name).read_bytes()) for name in ("forward.patch","reverse.patch","changes.zip")})


def run(d, gid, width, dest):
    dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    log = d/"server.log"
    if not log.exists():
        log = d.with_suffix(".log")
    url, = set(re.findall(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html", log.read_text()))
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html",url)
    assert re.fullmatch(r"g-[0-9a-f]{10}",gid)
    folder = d/"work/goals"/gid
    record = folder/"acceptance.json"
    assert not record.exists()
    rehearsal = json.loads((d/"work/authority.json").read_bytes())["rehearsal"]
    assert type(rehearsal) is bool
    key = json.loads((d/"work/.owner").read_bytes())
    observations = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
        version = browser.version
        page, blocked = connect(browser,url,key,width)
        def button(title):
            return page.get_by_role("button",name=title,exact=True).first
        page.on("dialog",lambda dialog:dialog.dismiss())
        page.on("response",lambda r:observations.append([r.request.method,r.url.split("?")[0].split("/")[-1],r.status])
                if r.request.method=="POST" or r.status>=400 else None)
        try:
            card = page.locator('[data-card-id="live-ws-'+gid+'"]').first
            if card.is_visible():
                card.click()
            button("查看分工与进度").or_(button("查看交付")).first.click(timeout=15000)
            button("下载修改前后文件").wait_for(timeout=18000)
            expect(button("演练签收" if rehearsal else "签收本次交付")).to_be_visible()
            expect(button("签收本次交付" if rehearsal else "演练签收")).to_have_count(0)
            button("下载修改前后文件").scroll_into_view_if_needed()
            page.screenshot(path=dest/"delivery.png")
            for name,title in [("changes.zip","下载修改前后文件"),("forward.patch","下载修改补丁"),
                               ("reverse.patch","下载回退补丁")]:
                if name=="forward.patch":
                    page.get_by_text("使用 Git 补丁",exact=True).first.click()
                with page.expect_download(timeout=30000) as data:
                    button(title).click()
                data.value.save_as(dest/name)
            assert not blocked and observations==[["POST","archive",200]],observations
            assert not record.exists()
        except Exception:
            page.screenshot(path=d/("trouble-"+str(width)+".png"))
            print("non-GET or failed",observations,"outside",len(blocked))
            print(page.locator("body").inner_text()[-900:].replace(key,"[redacted]"))
            raise
        finally:
            browser.close()
    latest = json.loads(sorted(folder.glob("trial-*.json"))[-1].read_bytes())
    req = (d/"work/private/trial-requests"/(latest+".json")).read_bytes()
    assert digest(req)==latest
    result = dict(width=width,chromium=version,trial=latest,post=observations,ownerAccepted=False,rehearsal=rehearsal,
                  outside=0,**compare(d,json.loads(req),dest))
    print(json.dumps(result,ensure_ascii=False))
    (dest/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    os.umask(0o077)
    run(Path(sys.argv[1]).resolve(),sys.argv[2],int(sys.argv[3]),Path(sys.argv[4]).resolve())
