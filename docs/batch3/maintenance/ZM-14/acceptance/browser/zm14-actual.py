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
mode="inspect"
width=int(sys.argv[3])
out=root/sys.argv[1]
out.mkdir()
revision=sys.argv[2]
app=root/f"zhan-project-{revision}/zhan-project/start.py"
home=root/"zm11-work"
data,=(home/".local/share/zhan").glob("zhan-projects-*/*/project")
source=root/"zm11-sources"
pre=read_json(root/"zm11-before.json")
receipt=read_json(root/"zm11-opening2/sent.json")
ticket=receipt["ticket"]
gid=receipt["goal"]
stage=data/"work/goals"/gid
report=stage/"verification-report.json"
check=run(app,"check")
assert check["revision"].startswith(revision)
summary=dict(mode=mode,release=check["revision"],manifest=check["manifestSha256"],goal=gid,order=ticket,desktop={})
def inventory(folder):
    return {str(f.relative_to(folder)):sha(f.read_bytes()) for f in folder.rglob("*") if f.is_file()}
def intact():
    assert pre["originals"]==inventory(source)==inventory(data/"samples")
    assert read_json(stage/"order-1.json")==ticket
    assert not any((stage/name).exists() for name in ("meta.json","decision-1.json","order-2.json","approved-plan.json","verification-report.json"))
    trial=read_json(stage/"trial-1.json")
    msg=data/"work/private/trial-requests"/(trial+".unresolved")
    assert sha(msg.read_bytes())=="b23cf2a4fae5703a27944d98b93c8f5cc55155e670cb5562092ba909f2e5d91f"
    summary["declaration"]=sha(msg.read_bytes())
    summary["sourceCount"]=len(pre["originals"])
    assert sorted((data/"work/goals").glob("g-*"))==[stage]
    assert not (stage/"acceptance.json").exists() and not (stage/"owner-return.json").exists()
    assert all(read_json(data/(k+".json"))==read_json(root/("zm11-"+k+"-public.json")) for k in pre["identities"])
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
    assert all(v[k]==read_json(root/f"zm11-{k}-public.json") for k in pre["identities"])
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
    record=details.value.json()
    assert item["progress"]=={"round":1,"step":"reviewUnresolved"}
    assert "独审结果未知" in "".join(summary["personal"]["label"])
    assert record["statusLabel"]=="独审结果未知" and record["status"]=="running"
    dev=record["development"]
    assert dev["phase"]=="trial" and dev["unresolvedReview"]=={"attempt":1}
    assert not ({"reviewUsage","roundReviews","nonconformingReview","insufficientReview","review"} & dev.keys())
    assert record["projectDelivery"]["verified"] is record["projectDelivery"]["accepted"] is False
    expect(task).to_contain_text("独审结果未知")
    expect(task).to_contain_text("实际用量未知")
    assert all(button(task,k).count()==0 for k in ("下载试用源码","签收本次交付","演练签收"))
    summary["task"]=task.inner_text().splitlines()
    summary["stage"]=dict(status=record["statusLabel"],summary=dev["summary"],attempt=dev["attempt"],
                          review=dev["unresolvedReview"],hasUsage="reviewUsage" in dev,verified=False)
    summary["overflow"]=p.evaluate("document.documentElement.scrollWidth-innerWidth")
    assert summary["overflow"]<=0
    shot(p,out/"04-task.png")
    assert not w.failures
    summary["posts"]=w.posts
    save("progress")
intact()
summary["ordersBefore"]=run(app,"orders","--data",data)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
    try:
        summary.update(browser=b.version,viewport=[width,844])
        with session(app,home,b,width,summary["desktop"],out,watcher=PersonalPage) as w:
            work(w)
    finally:
        b.close()
intact()
summary["ordersAfter"]=run(app,"orders","--data",data)
assert summary["ordersBefore"]==summary["ordersAfter"]
assert "独审结果未知" in summary["ordersAfter"]["goals"][0]["stage"]
summary.update(sourcesIntact=True,ownerAccepted=False)
save("result")
