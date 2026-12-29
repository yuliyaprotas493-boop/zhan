"""Run the frozen QA and additionally retain the public guide, review packet and screenshots."""
import sys, os, json
from hashlib import sha256
from pathlib import Path
from contextlib import contextmanager
from zipfile import ZipFile
from playwright.sync_api import expect
import test_zhan_idea_followup_candidate as qa
from test_zhan_personal_intake import shot
from test_zhan_text_maintenance import verify_patches

out=Path(sys.argv[4]).resolve().parent
spec=json.loads((qa.HERE/"materials.json").read_bytes())
session=qa.session
run_browser=qa.run_browser
inspect=qa.inspect_and_open
idea=qa.idea
original_send=qa.PersonalPage.change
sessions=0

@contextmanager
def screen(app,home,browser,row):
    global sessions
    sessions+=1
    with session(app,home,browser,row) as w:
        if sessions==2:w.page.set_viewport_size(dict(width=390,height=844))
        try:
            yield w
        except Exception:
            if not w.page.is_closed() and "#" not in w.page.url:
                w.page.screenshot(path=out/"failure.png")
            raise

def record_idea(w,case,sample,status):
    relation=idea(w,case,sample,status)
    shot(w.page,out/("01-active.png" if sessions==1 and status!=qa.READY else "02-returned-%d.png"%sessions))
    return relation

def record_change(w,label,op):
    if label=="打开原单":shot(w.page,out/("03-review-%d.png"%sessions))
    return original_send(w,label,op)

def record_inspection(w,stage,case,view,sample):
    task=inspect(w,stage,case,view,sample)
    shot(w.page,out/("04-task-%d.png"%sessions))
    if sessions==2:
        task.get_by_text("使用 Git 补丁",exact=True).first.click()
        for name,title in [("forward.patch","下载修改补丁"),("reverse.patch","下载回退补丁")]:
            with w.page.expect_download(timeout=90000) as req:
                qa.button(task,title).click()
            req.value.save_as(out/name)
    return task

def collect(app,home,browser,case,row,cli):
    run_browser(app,home,browser,case,row,cli)
    assert row["ownerAccepted"] is False and row["trialEqual"] and row["sourcesIntact"]
    for name in ["proof.zip","trial.zip","changes.zip","reviewer-public.json"]:
        data=(home/name).read_bytes()
        (out/name).write_bytes(data)
    with ZipFile(home/"proof.zip") as z:
        names=[n for n in z.namelist() if n.endswith(".sig")]
        proof=cli("verify","--packet",home/"proof.zip","--reviewer",home/"reviewer-public.json")
        assert len(names)==proof["reviewSignatures"]==row["receiptCount"]==qa.BASE["receiptCount"]==1
        assert proof["historyWaves"]==1 and len(proof["files"])==1
    restored=home/"restored"
    audit=cli("trial","--packet",home/"proof.zip","--reviewer",home/"reviewer-public.json",
              "--source",home/"project","--destination",restored)
    assert audit["trialArchiveSha256"]==row["downloads"]["trial.zip"] and audit["goal"]==row["goal"]
    for name,item in spec["files"].items():
        assert qa.digest((restored/name).read_bytes())==item["expected"]
        (home/"original"/name).parent.mkdir(parents=True,exist_ok=True)
        (home/"original"/name).write_bytes(case.originals[name])
    for name in ["forward.patch","reverse.patch"]:
        (home/name).write_bytes((out/name).read_bytes())
    verify_patches(home,case.originals,before=spec["before"],after=spec["after"])
    row.update(signatureCount=len(names),trial=audit,gitApplyRoundTrip=True,reviewerSha256=qa.digest((home/"reviewer-public.json").read_bytes()))
    print("Verified proof, both patches, offline reconstruction and no owner acceptance.",flush=True)
qa.session=screen
qa.PersonalPage.change=record_change
qa.idea=record_idea
qa.inspect_and_open=record_inspection
qa.run_browser=collect
qa.main()
