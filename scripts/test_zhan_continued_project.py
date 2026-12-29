"""Installed Chromium: close the actual app during delegated work and restart it cold.

All data is disposable. A test may withdraw its own grant but never presses an
acceptance button. The main path exercises direct project intake, distinct from
the separate personal-intent black-box run against these same original bytes.
"""
import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from test_zhan_personal_intake import button, shot
from test_zhan_project_kit import downloads, read_json, run, sha, wait_for
from test_zhan_project_switch import SHELF, CREATE, RESTART, session
from test_zhan_text_lifecycle import TestPage, ledger
from test_zhan_text_maintenance import verify_patches

ROOT=Path(__file__).resolve().parents[1]
SAMPLE=read_json(ROOT/"docs/batch3/maintenance/ZM-07/acceptance/materials.json")


def copy_guides(source):
    originals={}
    for name,item in SAMPLE["files"].items():
        data=subprocess.check_output(["git","show",SAMPLE["revision"]+":"+item["path"]],cwd=ROOT)
        assert sha(data)==item["original"]
        path=source/name
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        path.write_bytes(data)
        originals[name]=data
    return originals


def inspect_index(home,slot):
    index=home/".local/share/zhan/personal/continued-projects.sqlite3"
    with closing(sqlite3.connect(index.as_uri()+"?mode=ro",uri=True)) as db:
        row,=db.execute("SELECT phase,orders,returned,revision FROM grants WHERE id=?",(slot,)).fetchall()
    return dict(phase=row[0],orders=row[1],returned=row[2],revision=row[3])


def unlocked(data):
    """No launcher retains the exclusive project or profile lease after exit."""
    with (data/".running").open("rb") as handle:
        fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)


def create(w,source,originals,title):
    p=w.page
    w.allow.extend(("programs","preview"))
    button(p,"工程项目").click()
    button(p,"新建工程").click()
    button(p,"本机文字修订").click()
    p.get_by_label("项目名称",exact=True).fill(title)
    p.get_by_label("选择文本目录",exact=True).set_input_files(source)
    with p.expect_response("**"+SHELF+"/preview",timeout=120000) as preview:
        button(p,"核对授权范围").click()
    plan=preview.value.json()
    assert plan["orders"]==plan["remaining"]==1 and plan["title"]==title
    assert {f["path"]:f["sha256"] for f in plan["files"]}=={n:sha(b) for n,b in originals.items()}
    assert w.change(CREATE,"create")["preview"]==plan["preview"]
    return plan


def give_back(w,out):
    p=w.page
    if button(p,"返回工作台").is_visible():
        button(p,"返回工作台").click()
    button(p,"菜单与对话").click()
    with p.expect_response("**"+SHELF+"/continuation",timeout=90000) as eligibility:
        button(p,"返回个人空间").click()
    assert eligibility.value.ok,eligibility.value.status
    offer=eligibility.value.json()["offer"]
    assert offer and offer["orders"]==offer["unfinished"]==1
    expect(button(p,"返回并继续办理")).to_be_visible()
    assert button(p,"确认返回个人空间").is_visible()
    shot(p,out/"01-handoff.png")
    body=w.change("返回并继续办理","continue")
    assert set(body)=={"session","preview"} and body["preview"]==offer["preview"]
    assert w.posts==["launch"]
    return offer["orders"]


def item(page,name):
    return page.get_by_role("article",name=name,exact=True)


def progress(w,title):
    page=w.page
    entries=[]
    def notice(response):
        if response.url.endswith(SHELF+"/continuations"):
            assert response.status==200
            entries.append(response)
    page.on("response",notice)
    with page.expect_response("**"+SHELF+"/continuations",timeout=90000) as view:
        button(page,"工程项目").click()
    assert view.value.ok
    expect(item(page,title)).to_be_visible(timeout=60000)
    return entries


def markers(folder):
    return {p.name:sha(p.read_bytes()) for p in sorted(folder.glob("*.json"))}


def confirm_result(app,home,w,plan,data,gid,out):
    p=w.page
    with p.expect_response("**"+SHELF+"/"+plan["id"],timeout=60000) as remaining:
        button(p,plan["title"]).click()
    opened=remaining.value.json()
    assert opened["remaining"]==0 and opened["preview"]!=plan["preview"]
    assert {**opened,"remaining":1,"preview":plan["preview"]}==plan
    assert w.change(RESTART,"reopen")==dict(id=opened["id"],preview=opened["preview"])
    stage=data/"work/goals"/gid
    report=read_json(stage/"verification-report.json")
    assert report["verdict"]=="PASS" and all(report.get(k) is True for k in
                ("automaticDeliveryCheck","integrity_passed","task_passed"))
    assert report["verifiedCapsule"]==read_json(stage/"meta.json")["capsule"]["integrity"]
    reviewer=home/"reviewer.json"
    reviewer.write_text(json.dumps(plan["reviewer"]))
    w.allow.extend(("trial-copy","archive","proof"))
    downloads(p,gid,home,trial_copy=True,trial_label="下载完整试用副本")
    assert w.posts==["launch","trial-copy","archive","proof"]
    shot(p,out/"04-verified.png")
    result=run(app,"verify","--packet",home/"proof.zip","--reviewer",reviewer)
    assert result["goal"]==gid and result["package"]==sha((home/"changes.zip").read_bytes())
    with ZipFile(home/"trial.zip") as z:
        assert sorted(z.namelist())==sorted("project/"+k for k in SAMPLE["files"])
        for name,expected in SAMPLE["files"].items():
            assert sha(z.read("project/"+name))==expected["expected"]
    with ZipFile(home/"proof.zip") as z:
        trial=json.loads(z.read("trial.json"))
        evidence=json.loads(z.read("evidence.json"))
        assert "modelReview" not in evidence and trial["original"]==SAMPLE["wish"]
        assert trial["reviewer"]==plan["reviewer"] and trial["submission"]["engineer"]==plan["engineer"]
        assert len([name for name in z.namelist() if name.endswith(".sig")])==5
    restored=home/"restored"
    audit=run(app,"trial","--packet",home/"proof.zip","--reviewer",reviewer,
              "--source",home/"original","--destination",restored)
    assert audit["trialArchiveSha256"]==sha((home/"trial.zip").read_bytes())
    assert audit["sourceCount"]==3 and audit["changedCount"]==2 and audit["goal"]==gid
    originals={}
    for name,expected in SAMPLE["files"].items():
        assert sha((restored/name).read_bytes())==expected["expected"]
        originals[name]=(home/"original"/name).read_bytes()
        assert sha(originals[name])==expected["original"]
    verify_patches(home,originals,before=SAMPLE["before"],after=SAMPLE["after"])
    # These fixed documentation inputs are public project history. No user data,
    # operator secrets or live accounts are accepted by this test.
    for name in ("trial.zip","changes.zip","proof.zip","forward.patch","reverse.patch"):
        (out/name).write_bytes((home/name).read_bytes())
    (out/"reviewer-public.json").write_bytes(reviewer.read_bytes())
    return dict(trial=sha((home/"trial.zip").read_bytes()),proof=sha((home/"proof.zip").read_bytes()),
                changes=result["package"],signatures=5,gitApplyRoundTrip=True,
                offlineTrial=True,reviewerPublicSha256=sha(reviewer.read_bytes()))


def revoked(w,profile,stage,project,title,slot,prior,out):
    p=w.page
    progress(w,title)
    card=item(p,title)
    expect(card).to_contain_text("需进工程查看",timeout=90000)
    assert inspect_index(profile,slot)["phase"]=="attention" and markers(stage)==prior
    assert "确认打开工程" not in card.inner_text() and not card.get_by_role("button",name=title).count()
    shot(p,out/"02-suspended.png")
    r=w.send("project-shelf/continuations/stop","停止续办")
    assert r.status==200 and r.json()["items"][0]["phase"]=="stopped"
    expect(card).to_contain_text("已停止续办",timeout=60000)
    assert markers(stage)==prior
    shot(p,out/"03-stopped.png")
    unlocked(project)


def exercise(app,browser,home,out,case):
    revision=run(app,"check")["revision"]
    source=home/"original"
    originals=copy_guides(source)
    title=SAMPLE["title"]
    sessions=[{},{}]
    evidence={}
    with session(app,home,browser,390,sessions[0],out,watcher=TestPage) as w:
        plan=create(w,source,originals,title)
        slot=plan["id"]
        data,=(home/".local/share/zhan").glob("zhan-projects-*/"+slot+"/project")
        gid=w.issue(SAMPLE["wish"])
        stage=data/"work/goals"/gid
        wait_for(stage/"order-1.json",90)
        order=sha((stage/"order-1.json").read_bytes())
        assert not (stage/"verification-report.json").exists()
        give_back(w,out)
        print("续办许可已交回个人空间",gid,flush=True)
        assert not w.failures
    assert sessions[0]["exit"]==0
    unlocked(data)
    unlocked(home/".local/share/zhan/personal")
    first=inspect_index(home,slot)
    assert first["phase"]=="granted" and first["orders"]==1 and first["returned"]==0
    before=markers(stage)
    assert "verification-report.json" not in before and before["order-1.json"]==order
    print("应用已退出，原工程锁已释放，未交付",sorted(before),flush=True)
    withdrawal=data/"work/DEVELOPMENT_REVOKED"
    if case=="withdraw":
        withdrawal.touch(mode=0o600,exist_ok=False)
    with session(app,home,browser,1280,sessions[1],out,watcher=TestPage) as w:
        start=monotonic()
        p=w.page
        expect(p.get_by_text("有续办记录，打开查看进展",exact=True).first).to_be_visible(timeout=60000)
        if case=="withdraw":
            revoked(w,home,stage,data,title,slot,before,out)
        else:
            entries=progress(w,title)
            card=item(p,title)
            shot(p,out/"02-continued.png")
            expect(card).to_contain_text("有回件，请打开工程核对",timeout=300000)
            took=round((monotonic()-start)*1000)
            shot(p,out/"03-arrived.png")
            phases=[r.json()["items"][0]["phase"] for r in entries]
            assert w.posts==["launch"] and phases[-1]=="returned"
            assert all(phase in ("queued","working","returned") for phase in phases)
            print("原单在个人空间完成，用时",took,"ms",phases,flush=True)
            assert inspect_index(home,slot)["phase"]=="returned"
            assert sha((stage/"order-1.json").read_bytes())==order
            unlocked(data)
            evidence.update(phases=phases,afterReopenMs=took)
            evidence.update(confirm_result(app,home,w,plan,data,gid,out))
        assert not w.failures
    assert sessions[1]["exit"]==0
    unlocked(data)
    if case=="withdraw":
        withdrawal.unlink()
        sessions.append({})
        with session(app,home,browser,390,sessions[2],out,watcher=TestPage) as w:
            progress(w,title)
            expect(item(w.page,title)).to_contain_text("已停止续办",timeout=60000)
            assert w.posts==["launch"] and markers(stage)==before
            unlocked(data)
    assert all(item["exit"]==0 for item in sessions)
    assert not (stage/"acceptance.json").exists() and sha((stage/"order-1.json").read_bytes())==order
    assert ledger(data)==dict(development_orders=1,development_returns=0,development_reuse=0)
    assert {n:(source/n).read_bytes() for n in originals}==originals
    last=inspect_index(home,slot)
    assert last["revision"]==first["revision"]
    assert last["phase"]==("stopped" if case=="withdraw" else "returned")
    assert last["returned"]==int(case=="restart")
    result=dict(revision=revision,case=case,goal=gid,orderSha256=order,sessions=sessions,
                chromium=browser.version,first=first["phase"],last=last["phase"],quotaSpent=1,
                liveDispatch=False,userAccepted=False,outputs=evidence,pausedFiles=sorted(before))
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print("PASS",case,"三份原件未变，未代签收，同单同额度。",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--case",choices=("restart","withdraw"),required=True)
    opts=cli.parse_args()
    opts.output.mkdir()
    with TemporaryDirectory(prefix="zhan-continuation-",dir="/tmp") as home,sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            exercise(opts.app.resolve(),browser,Path(home),opts.output,opts.case)
        finally:
            browser.close()
