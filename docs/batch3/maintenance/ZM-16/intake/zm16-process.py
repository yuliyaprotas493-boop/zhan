"""Open one existing V9 work order, using the saved words and installed desktop.
No signoff or decision is taken in this browser. Monitor one explicitly chosen phase.
"""
import sys
import os
import re
from time import monotonic
import json
from urllib.parse import urlsplit
from pathlib import Path
from zipfile import ZipFile
from test_zhan_project_switch import API,SHELF,session,button,shot,read_json,run,wait_for,sha,sync_playwright,expect
from test_zhan_idea_followup_candidate import PersonalPage

os.umask(0o077)
root=Path(__file__).resolve().parent
mode=sys.argv[1]
assert mode in ("trial","inspect","report","deliver","receive")
out=root/sys.argv[2]
out.mkdir()
revision=sys.argv[3] if len(sys.argv)>3 else "f8aff785"
app=root/f"zhan-project-{revision}/zhan-project/start.py"
home=root/"zm16-work"
data,=(home/".local/share/zhan").glob("zhan-projects-*/*/project")
source=root/"zm16-sources"
pre=read_json(root/"zm16-before.json")
receipt=read_json(root/"zm16-opening/sent.json")
ticket=receipt["ticket"]
gid=receipt["goal"]
stage=data/"work/goals"/gid
report=stage/"verification-report.json"
check=run(app,"check")
assert check["revision"]==receipt["revision"]==pre["revision"] and revision=="f8aff785"
assert gid=="g-282d0831e8" and ticket=="af83681cd8cd28d759e8050456b119e00da09cbb9872456ed09295ff018176b1"
assert sha((app.parents[1]/"zhan-project-f8aff785.zip").read_bytes())==pre["package"]
summary=dict(mode=mode,release=check["revision"],manifest=check["manifestSha256"],goal=gid,order=ticket,desktop={})
def inventory(folder):
    return {str(f.relative_to(folder)):sha(f.read_bytes()) for f in folder.rglob("*") if f.is_file()}
def intact():
    assert pre["originals"]==inventory(source)==inventory(data/"samples")
    assert read_json(stage/"order-1.json")==ticket
    assert sorted((data/"work/goals").glob("g-*"))==[stage]
    assert not (stage/"acceptance.json").exists() and not (stage/"owner-return.json").exists()
    assert all(read_json(data/(k+".json"))==read_json(root/("zm16-"+k+"-public.json")) for k in pre["identities"])
def save(label):
    (out/(label+".json")).write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    print(label,gid,flush=True)

def work(w):
    p=w.page
    card=p.locator(".mv9-task-section .wish-row").filter(has_text=receipt["original"][:14])
    expect(card).to_contain_text(receipt["title"],timeout=70000)
    shot(p,out/"01-progress.png")
    if card.get_attribute("aria-expanded")=="false":
        card.click()
    button(p,"查看讨论").click()
    box=p.locator(".discussion")
    expect(box).to_contain_text(receipt["original"])
    line=box.get_by_role("region",name=receipt["title"],exact=True)
    expect(button(line,"核对原工程")).to_be_visible(timeout=70000)
    shot(p,out/"02-idea.png")
    progress=w.follow[-1].json()
    item,=progress["items"]
    assert progress["blocked"]==0 and item["id"]==data.parent.name and item["changed"] is False
    assert w.posts==["launch"] and not w.reads
    summary["personal"]=dict(phase=item["phase"],label=line.inner_text().splitlines())
    with p.expect_response("**"+SHELF+"/"+item["id"],timeout=150000) as checked:
        button(line,"核对原工程").click()
    assert checked.value.ok
    v=checked.value.json()
    assert v["id"]==item["id"] and v["title"]==receipt["title"] and v["orders"]==1 and v["remaining"]==0
    assert all(v[k]==read_json(root/f"zm16-{k}-public.json") for k in pre["identities"])
    assert len(v["files"])==55 and {r["path"]:r["sha256"] for r in v["files"]}==pre["originals"]
    summary.update(remaining=0,originals=len(v["files"]))
    checkup=p.get_by_role("dialog",name="核对授权范围")
    expect(button(checkup,"打开原单")).to_be_visible(timeout=70000)
    expect(checkup).to_contain_text("剩余 0 张")
    for k in pre["identities"]:
        expect(checkup).to_contain_text(v[k]["public_key"])
    shot(p,out/"03-review.png")
    before=w.origin
    with p.expect_response(lambda r:r.url.endswith(API+"workspaces") and urlsplit(r.url).netloc!=before and r.ok,timeout=210000) as listing:
        with p.expect_response("**"+API+"workspaces/"+gid,timeout=210000) as details:
            payload=w.change("打开原单","reopen")
    assert payload==dict(id=item["id"],preview=v["preview"],link=item["link"])
    assert listing.value.ok and details.value.ok
    channel=listing.value.json()
    assert channel["projectShelf"]["focusGoal"]==details.value.json()["id"]==gid
    assert channel["development"]["calls"]==0 and not channel["development"].get("localText")
    assert p.evaluate("async()=> (await fetch('/api/stage-e/integration',{cache:'no-store'})).json()")["liveDispatch"] is False
    summary.update(focusGoal=gid,hostCalls=0,liveDispatch=False)
    task=p.get_by_role("dialog",name="详情",exact=True)
    expect(task).to_contain_text("任务详情",timeout=60000)
    expect(task).to_contain_text(receipt["original"],timeout=60000)
    assert w.posts==["launch"] and item["link"] not in p.url and gid not in p.url
    save("opened")
    if mode=="receive":
        assert not (root/"zm16-relay-attempt").exists()
        shot(p,out/"04-task.png")
        button(p,"返回工作台").click()
        button(p,"菜单与对话").click()
        with p.expect_response("**"+SHELF+"/continuation",timeout=90000) as preview:
            button(p,"返回个人空间").click()
        assert preview.value.ok
        offer=preview.value.json()["offer"]
        assert offer and offer["orders"]==offer["unfinished"]==1 and offer["relay"] is True
        expect(button(p,"返回并接收回件")).to_be_visible()
        expect(button(p,"确认返回个人空间")).to_be_visible()
        shot(p,out/"05-grant.png")
        with (root/"zm16-relay-attempt").open("x") as f:
            print(gid,file=f)
            f.flush()
            os.fsync(f.fileno())
        body=w.change("返回并接收回件","continue")
        assert body==dict(session=channel["projectShelf"]["session"],preview=offer["preview"],relay=True)
        assert w.posts==["launch"]
        assert p.evaluate("async()=> (await fetch('/api/stage-e/integration',{cache:'no-store'})).json()")["liveDispatch"] is False
        card=p.locator(".mv9-task-section .wish-row").filter(has_text=receipt["original"][:14])
        expect(card).to_contain_text("等待工程作者交回",timeout=120000)
        expect(card).to_contain_text("已允许接收回件",timeout=120000)
        shot(p,out/"06-personal.png")
        summary.update(relay=True,allowedOrders=1,remaining=0,personalAfter=card.inner_text().splitlines())
        save("grant")
        return
    if mode=="trial":
        wait_for(stage/"trial-1.json",180)
        trial=read_json(stage/"trial-1.json")
        assert re.fullmatch(r"[a-f0-9]{64}",trial)
        packet=data/"work/private/trial-requests"/(trial+".json")
        assert sha(packet.read_bytes())==trial
        assert not (stage/"approved-plan.json").exists() and not (stage/"meta.json").exists()
        summary.update(trial=trial)
        print("Trial awaiting independent review",trial,flush=True)
        expect(task).to_contain_text(re.compile("独审|复核"),timeout=45000)
    if mode in ("report","deliver"):
        wait_for(report,300)
        until=monotonic()+300
        while read_json(report)["verdict"]=="PENDING" and monotonic()<until:
            p.wait_for_timeout(500)
        final=read_json(report)
        summary["delivery"]={k:final.get(k) for k in ("verdict","task_passed","integrity_passed","automaticDeliveryCheck")}
        save("state")
        assert summary["delivery"]==dict(verdict="PASS",task_passed=True,integrity_passed=True,automaticDeliveryCheck=True)
        expect(button(task,"下载试用源码")).to_be_visible(timeout=120000)
    summary["task"]=task.inner_text().splitlines()
    shot(p,out/"04-task.png")
    if mode=="deliver":
        expect(button(task,"签收本次交付")).to_be_visible()
        assert not button(task,"演练签收").count()
        w.allow.extend(("trial-copy","archive","proof"))
        for f,label in [("trial.zip","下载试用源码"),("changes.zip","下载修改前后文件"),("proof.zip","下载独审核对包"),
                        ("forward.patch","下载修改补丁"),("reverse.patch","下载回退补丁")]:
            if f=="proof.zip":task.get_by_text("查看独审依据",exact=True).first.click()
            if f=="forward.patch":task.get_by_text("使用 Git 补丁",exact=True).first.click()
            with p.expect_download(timeout=120000) as dl:
                button(task,label).click(timeout=45000)
            dl.value.save_as(out/f)
        summary["downloads"]={f.name:sha(f.read_bytes()) for f in out.iterdir() if f.suffix in (".zip",".patch")}
        assert w.posts==["launch","trial-copy","archive","proof"]
    else:
        assert w.posts==["launch"]
    summary["posts"]=w.posts
    assert not w.failures
    save("progress")
intact()
summary["ordersBefore"]=run(app,"orders","--data",data)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
    try:
        summary.update(browser=b.version,viewport=[390,844])
        with session(app,home,b,390,summary["desktop"],out,watcher=PersonalPage) as w:
            work(w)
    finally:
        b.close()
if mode=="deliver":
    public=root/"zm16-reviewer-public.json"
    assert sha(public.read_bytes())==pre["identities"]["reviewer"]
    args=("--packet",out/"proof.zip","--reviewer",public)
    result=run(app,"verify",*args)
    trial=run(app,"trial",*args,"--source",source,"--destination",out/"restored")
    assert trial["trial"]==result["trial"] and trial["goal"]==result["goal"]==gid
    assert result["package"]==summary["downloads"]["changes.zip"] and trial["trialArchiveSha256"]==summary["downloads"]["trial.zip"]
    with ZipFile(out/"trial.zip") as z:
        files=inventory(out/"restored")
        assert sorted(z.namelist())==sorted("project/"+k for k in files)
        assert len(files)==len(pre["originals"])==trial["sourceCount"]
        assert all(sha(z.read("project/"+k))==v for k,v in files.items())
    summary.update(proof=result,restored=trial)
intact()
summary["ordersAfter"]=run(app,"orders","--data",data)
summary.update(sourcesIntact=True,ownerAccepted=False)
save("result")
