"""Maintain Zhan's real 09b61bf7 project guide via Chromium and the installed app.

This owner supplies no terminal identities, signs no receipt, and never calls a
builder or auditor. Verify the public keys from the authorization preview, not
a key discovered inside the returned archive. Keep only non-secret evidence.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_personal_intake import button, shot
from test_zhan_project_kit import downloads, read_json, run, sha, wait_for
from test_zhan_project_switch import API, CREATE, RESTART, SHELF, session

ROOT=Path(__file__).resolve().parents[1]
REFERENCE="09b61bf7e4e8425b067b0b855321beb1bdca6f79"
FILES={
    "README-project.md":"05753a99bca967888946d6059d14d4b0fa8de1cee1e2fa3d42f3bfdcc959bae9",
    "ZM-05/README.md":"be56809f64bd3f159d513fcf538dc00850249b0d0b654564085d53be206d18ac",
    "README.md":"08a4d28c5c8ee7d4cd11e4c07511ec3275d66154a61e588023e79a9a53cba6bc",
}
MATCHES={"README-project.md":4,"ZM-05/README.md":1}
NAME="绽的工程使用说明"
BEFORE,AFTER="私有终端","仅本人可见的终端"
GOAL=f"把“{BEFORE}”改成“{AFTER}”"


def samples(dest):
    source={}
    dest.mkdir()
    for name,expected in FILES.items():
        raw=subprocess.check_output(["git","show",REFERENCE+":docs/batch3/maintenance/"+name],cwd=ROOT)
        assert sha(raw)==expected and raw.count(BEFORE.encode())==MATCHES.get(name,0)
        path=dest/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(raw)
        source[name]=raw
    return source


def open_project(w,out,source):
    p=w.page
    w.allow.extend(("deliberations","programs","preview"))
    button(p,"说说我的想法").click()
    p.locator("textarea:visible").fill(GOAL)
    button(p,"仅讨论").click()
    expect(p.locator(".discussion")).to_contain_text(GOAL)
    with p.expect_response("**"+SHELF) as listing:
        p.locator(".discussion").get_by_role("button",name="工程项目",exact=True).click()
    assert listing.value.json()==dict(items=[],blocked=0)
    button(p,"新建工程").click()
    button(p,"本机文字修订").click()
    p.get_by_label("项目名称",exact=True).fill(NAME)
    p.get_by_label("选择文本目录",exact=True).set_input_files(source)
    assert not p.get_by_label("工程作者公开身份",exact=True).count()
    assert w.posts==["launch","deliberations"]
    shot(p,out/"00-method.png")
    with p.expect_response("**"+SHELF+"/programs") as identities:
        button(p,"核对授权范围").click()
    assert identities.value.ok,identities.value.status
    roles=identities.value.json()
    assert set(roles)=={"engineer","reviewer"} and roles["engineer"]["public_key"]!=roles["reviewer"]["public_key"]
    for role,person in roles.items():
        assert set(person)=={"member","instance","public_key","family"}
        assert person["instance"]==role+"-"+sha256(bytes.fromhex(person["public_key"])).hexdigest()[:32]
        expect(p.get_by_text(person["public_key"],exact=True)).to_be_visible()
    assert roles["engineer"]["family"]=="rust-text-edit-v1"
    assert roles["reviewer"]["family"]=="python-text-check-v1"
    toggle=button(p,"查看文件摘要")
    expect(toggle).to_have_attribute("aria-expanded","false")
    toggle.click()
    for name,value in FILES.items():
        row=p.get_by_role("listitem").filter(has=p.get_by_text(name,exact=True))
        expect(row.get_by_text(value,exact=True)).to_be_visible()
        assert row.evaluate("(row) => row.scrollWidth <= row.clientWidth")
    shot(p,out/"01-digests.png")
    button(p,"收起文件摘要").click()
    expect(toggle).to_have_attribute("aria-expanded","false")
    expect(p.get_by_text(next(iter(FILES.values())),exact=True)).to_have_count(0)
    assert w.posts==["launch","deliberations","programs","preview"]
    assert not list((source.parent/".local/share/zhan").glob("zhan-projects-*"))
    shot(p,out/"01-authorize.png")
    request=w.change(CREATE,"create")
    assert all(request["form"][role]==person for role,person in roles.items())
    assert request["form"]["orders"]==1 and request["form"]["title"]==NAME
    assert {row["path"]:row["sha256"] for row in request["form"]["files"]}==FILES
    return roles


def issue(w,out,*,require_preview):
    p=w.page
    with p.expect_response("**"+API+"personal-intake") as choice:
        button(p,"从个人空间选择").click()
    entry,=choice.value.json()["items"]
    assert entry["title"]==GOAL and not entry["revised"]
    ref=entry["ref"]
    url="**"+API+"personal-intake/"+ref
    dialog=p.get_by_role("dialog",name="从个人空间选择")
    with p.expect_response(url) as checked:
        dialog.get_by_role("button",name=re.compile("把“私有终端”")).click()
    preview=checked.value.json()
    assert preview["text"]==GOAL and preview["remaining"]==1 and preview["paths"]==sorted(FILES)
    assert preview["engineer"]=="local-text-editor" and preview["reviewer"]=="local-text-auditor"
    if require_preview:
        assert preview["textPlan"]==dict(before=BEFORE,after=AFTER,matches=MATCHES)
        expect(dialog).to_contain_text("4 处")
    expect(button(p,"交办这句话")).to_be_visible()
    shot(p,out/"02-confirm.png")
    w.allow.append(ref)
    started=monotonic()
    with p.expect_response(url,timeout=90000) as sent:
        button(p,"交办这句话").click()
    assert sent.value.ok and sent.value.request.post_data_json==dict(preview=preview["preview"]),sent.value.status
    gid=sent.value.json()["id"]
    assert re.fullmatch("g-[0-9a-f]{10}",gid) and w.posts==["launch",ref]
    p.close()
    return gid,started


def verify_patches(home,originals,*,before=BEFORE,after=AFTER):
    """Exercise the exact two downloads with ordinary Git on an isolated copy."""
    copy=home/"patch-project"
    copy.mkdir()
    for name,raw in originals.items():
        (copy/name).parent.mkdir(exist_ok=True,parents=True)
        (copy/name).write_bytes(raw)
    env=dict(HOME=str(copy.parent),PATH=os.defpath,GIT_CONFIG_NOSYSTEM="1",
             GIT_CONFIG_GLOBAL=os.devnull,GIT_CEILING_DIRECTORIES=str(copy.parent))
    for patch in ("forward.patch","reverse.patch"):
        for flags in (["--check"],[]):
            subprocess.run(["git","apply",*flags,str(home/patch)],cwd=copy,
                           env=env,check=True,timeout=20)
        expected={k:v.replace(before.encode(),after.encode()) for k,v in originals.items()} \
                if patch=="forward.patch" else originals
        assert {p.relative_to(copy).as_posix():p.read_bytes()
                for p in copy.rglob("*") if p.is_file()}==expected


def verify_offline(app,home,roles,source,originals,gid):
    key=home/"reviewer-public.json"
    key.write_text(json.dumps(roles["reviewer"]))
    packet=home/"proof.zip"
    result=run(app,"verify","--packet",packet,"--reviewer",key)
    assert result["goal"]==gid and result["package"]==sha((home/"changes.zip").read_bytes())
    restored=home/"restored"
    trial=run(app,"trial","--packet",packet,"--reviewer",key,"--source",source,"--destination",restored)
    assert trial==dict(goal=gid,trial=result["trial"],sourceCount=3,changedCount=2,
                       trialArchiveSha256=sha((home/"trial.zip").read_bytes()))
    with ZipFile(packet) as z:
        t=json.loads(z.read("trial.json"))
        proof=json.loads(z.read("evidence.json"))
        assert t["submission"]["engineer"]==roles["engineer"] and t["reviewer"]==roles["reviewer"]
        assert t["original"]==GOAL and t["sources"]==FILES
        assert "modelReview" not in proof and "逐字" in proof["reason"]
        report=json.loads(proof["rawLogs"]["text-check.json"])
        assert report["matches"]==MATCHES and report["sources"]==FILES
        assert len([k for k in z.namelist() if k.endswith(".sig")])==5
    with ZipFile(home/"trial.zip") as z:
        assert set(z.namelist())=={"project/"+n for n in originals}
        for name,before in originals.items():
            expected=before.replace(BEFORE.encode(),AFTER.encode())
            assert expected==z.read("project/"+name)==(restored/name).read_bytes()
            assert report["results"][name]==sha(expected)
            assert (source/name).read_bytes()==before
    verify_patches(home,originals)
    return trial


def exercise(app,home,browser,out,*,require_preview):
    info=run(app,"check")
    source=home/"manual"
    originals=samples(source)
    sessions=[{},{}]
    with session(app,home,browser,390,sessions[0],out) as w:
        roles=open_project(w,out,source)
        project,=(home/".local/share/zhan").glob("zhan-projects-*/*/project")
        assert run(app,"orders","--data",project)["goals"]==[]
        gid,started=issue(w,out,require_preview=require_preview)
        folder=project/"work/goals"/gid
        print("已关闭浏览器页面。未打开外部终端。",flush=True)
        timing={}
        for phase,name in (("ordered","order-1.json"),("candidate","trial-1.json"),
                           ("approved","approved-plan.json"),("writing","meta.json"),
                           ("checking","verification-report.json")):
            wait_for(folder/name,180)
            timing[phase]=round(1000*(monotonic()-started))
            print(phase,timing[phase],flush=True)
        # The host explicitly publishes PENDING before measuring independent
        # integrity. Existence alone is never evidence of a final verdict.
        until=monotonic()+180
        verdict=read_json(folder/"verification-report.json")
        while verdict["verdict"]=="PENDING" and monotonic()<until:
            sleep(.25)
            verdict=read_json(folder/"verification-report.json")
        timing["delivery"]=round(1000*(monotonic()-started))
        print("delivery",timing["delivery"],{k:verdict.get(k) for k in
              ("verdict","task_passed","integrity_passed","automaticDeliveryCheck")},flush=True)
        assert verdict["verdict"]=="PASS" and all(verdict[k] is True for k in
                           ("task_passed","integrity_passed","automaticDeliveryCheck"))
        assert not (folder/"acceptance.json").exists()
    with session(app,home,browser,1280,sessions[1],out) as w:
        p=w.page
        with p.expect_response("**"+SHELF) as projects:
            button(p,"工程项目").click()
        item,=projects.value.json()["items"]
        with p.expect_response("**"+SHELF+"/"+item["id"]) as review:
            button(p,NAME).click()
        view=review.value.json()
        assert view["remaining"]==0 and all(view[r]==person for r,person in roles.items())
        w.change(RESTART,"reopen")
        assert len(run(app,"orders","--data",project)["goals"])==1
        w.allow.extend(("trial-copy","archive","proof"))
        downloads(p,gid,home,trial_copy=True,trial_label="下载完整试用副本")
        assert w.posts==["launch","trial-copy","archive","proof"]
        shot(p,out/"03-delivery.png")
    trial=verify_offline(app,home,roles,source,originals,gid)
    assert not (folder/"acceptance.json").exists()
    evidence=dict(revision=info["revision"],sourceRevision=REFERENCE,protocol="zhan.text-check.v1",
                  goal=gid,scope=FILES,chromium=browser.version,sessions=sessions,timesMs=timing,
                  changed=MATCHES,reviewSignatures=5,trial=trial,ownerAccepted=False,liveDispatch=False,
                  gitApplyRoundTrip=True,
                  proofKeySha256=sha((home/"reviewer-public.json").read_bytes()),programs=roles)
    for name in ("reviewer-public.json","proof.zip","changes.zip","forward.patch","reverse.patch","trial.zip"):
        (out/name).write_bytes((home/name).read_bytes())
    (out/"result.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+"\n")
    print("PASS 两份修改、一份未改。交付、回退、独审和试用副本均已复核。未代签收。",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    opts=parser.parse_args()
    opts.output.mkdir()
    with TemporaryDirectory(prefix="maintenance-") as tmp,sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            exercise(opts.app.resolve(),Path(tmp),browser,opts.output,require_preview=True)
        finally:
            browser.close()
