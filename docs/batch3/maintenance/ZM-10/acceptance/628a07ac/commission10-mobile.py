"""Real Chromium on the installed ZM-10, at a narrow viewport. No user signoff."""
import sys, json
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile
from playwright.sync_api import expect
from test_zhan_personal_intake import shot
from test_zhan_text_maintenance import verify_patches
import test_zhan_idea_commission_candidate_qa as qa

out=Path(sys.argv[4]).resolve().parent
session=qa.session
read=qa.record_note
approve=qa.review
results=qa.downloads
original=qa.verify

@contextmanager
def small(app,home,browser,width,report,target,*,watcher):
    with session(app,home,browser,390,report,out,watcher=watcher) as w:
        yield w

def recorded(steps,case,view,project,cli):
    read(steps,case,view,project,cli)
    print("Recorded without opening a project.", flush=True)
    qa.button(steps.p,qa.START).scroll_into_view_if_needed()
    shot(steps.p,out/"01-idea.png")

def scope(steps,group,view,project,case):
    token=approve(steps,group,view,project,case)
    if group=="dispatch":
        shot(steps.p,out/"02-review.png")
        qa.button(steps.p,qa.OPEN).scroll_into_view_if_needed()
        shot(steps.p,out/"03-open.png")
    return token

def retain(steps,home):
    p=steps.p
    shot(p,out/"04-return.png")
    results(steps,home)
    p.get_by_text("使用 Git 补丁",exact=True).first.click()
    for name,label in [("forward.patch","下载修改补丁"),("reverse.patch","下载回退补丁")]:
        with p.expect_download(timeout=90000) as dl:
            qa.button(p,label).click(timeout=45000)
        dl.value.save_as(home/name)
    for name in ["trial.zip","changes.zip","proof.zip","forward.patch","reverse.patch"]:
        (out/name).write_bytes((home/name).read_bytes())

def checked(steps,home,cli,project,view,case):
    original(steps,home,cli,project,view,case)
    assert not (project/"work/goals"/steps.row["goal"]/"acceptance.json").exists()
    key=(home/"reviewer-public.json").read_bytes()
    (out/"reviewer-public.json").write_bytes(key)
    args=("--packet",out/"proof.zip","--reviewer",out/"reviewer-public.json")
    data=cli("verify",*args)
    assert data["reviewSignatures"]==steps.row["receiptCount"]==1
    with ZipFile(out/"proof.zip") as z:
        assert sum(n.endswith(".sig") for n in z.namelist())==data["reviewSignatures"]
    trial=cli("trial",*args,"--source",home/"source","--destination",home/"exported")
    assert trial["trialArchiveSha256"]==steps.row["downloads"]["trial.zip"]
    case.check_tree(home/"exported",trial=True)
    for k,v in case.originals.items():
        (home/"original"/k).parent.mkdir(parents=True,exist_ok=True)
        (home/"original"/k).write_bytes(v)
    verify_patches(home,case.originals,before=qa.SPEC["before"],after=qa.SPEC["after"])
    steps.row.update(trial=trial,reviewerSha256=qa.digest(key),signatureCount=data["reviewSignatures"],
                     gitApplyRoundTrip=True,viewport=390)
    print("Both Git patches applied, trial reconstructed and no acceptance.",flush=True)

def action(steps,gid,verb,label):
    w=steps.w
    path=qa.API+"workspaces/"+gid+"/action"
    assert w.armed is None
    w.armed=path
    with steps.p.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path==path,timeout=90000) as post:
        steps.click("control",label)
    response=post.value
    assert response.request.post_data_json=={"action":verb}
    assert response.ok and w.armed is None,(verb,response.status)
    body=response.json()
    assert body["id"]==gid and bool(body.get("paused"))==(verb=="pause")
    steps.row[verb]=dict(id=body["id"],status=body["status"],paused=body.get("paused"))
    print(verb,steps.row[verb],flush=True)

def pause(app,home,browser,cli,case,row):
    with small(app,home,browser,390,row["application"],out,watcher=qa.Watch) as w:
        steps=qa.Steps(w,row)
        try:
            view,project=qa.register(steps,home,case,cli)
            qa.record_note(steps,case,view,project,cli)
            qa.review(steps,"cancel",view,project,case)
            qa.cancel(steps,case,project,cli,"cancel")
            stage=qa.submit(steps,project,view,case)
            gid=stage.name
            action(steps,gid,"pause","暂停派工")
            expect(qa.button(w.page,"继续办理")).to_be_visible(timeout=90000)
            ticket=qa.digest((stage/"mandate.json").read_bytes())
            shot(w.page,out/"paused.png")
            row["whilePaused"]=cli("orders","--data",project)
            assert len(row["whilePaused"]["goals"])==1 and row["whilePaused"]["goals"][0]["goal"]==gid
            w.page.reload(wait_until="commit")
            expect(qa.button(w.page,"继续办理")).to_be_visible(timeout=90000)
            assert not (stage/"verification-report.json").exists()
            assert qa.digest((stage/"mandate.json").read_bytes())==ticket
            action(steps,gid,"resume","继续办理")
            qa.wait_for_delivery(steps,case,stage)
            assert qa.digest((stage/"mandate.json").read_bytes())==ticket
            row["mandate"]=ticket
            qa.downloads(steps,home)
            steps.totals()
            assert w.posts==["launch","action","action","trial-copy","archive","proof"]
        except Exception:
            qa.keep_screen(steps)
            raise
    qa.verify(steps,home,cli,project,view,case)
    assert row["report"]==qa.OLD["report"]

qa.session=small
qa.record_note=recorded
qa.review=scope
qa.downloads=retain
qa.verify=checked
qa.run(Path(sys.argv[1]).resolve(),Path(sys.argv[4]),sys.argv[2],sys.argv[3],
       pause if "--pause" in sys.argv[5:] else qa.scenario)
