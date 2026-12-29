"""Personal side of an active local project. Read-only checks, never start the project."""
from test_zhan_project_switch import session, sync_playwright, button, shot, expect, run, read_json
from test_zhan_idea_followup_candidate import PersonalPage
from pathlib import Path
import json, sys, os
from time import monotonic
from hashlib import sha256
os.umask(0o077)
base=Path(__file__).resolve().parent
name=sys.argv[1]
rev=sys.argv[2] if len(sys.argv)>2 else "f8aff785"
out=base/name
out.mkdir()
home=base/"zm16-work"
app=base/f"zhan-project-{rev}/zhan-project/start.py"
req=read_json(base/"zm16-opening/sent.json")
project,=(home/".local/share/zhan").glob("zhan-projects-*/*/project")
goal=req["goal"]
detail=project/"work/goals"/goal
record=dict(revision=run(app,"check")["revision"],before=run(app,"orders","--data",project),desktop={},goal=goal)
assert not (detail/"acceptance.json").exists()
assert read_json(detail/"order-1.json")==req["ticket"]
assert (base/"zm16-relay-attempt").read_text().strip()==goal
assert record["revision"]==req["revision"]
assert record["before"]["limit"]==len(record["before"]["goals"])==1
record["liveDispatch"]=record["ownerAccepted"]=False
round_number=int(sys.argv[3]) if len(sys.argv)>3 else 1
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
    try:
        with session(app,home,b,390,record["desktop"],out,watcher=PersonalPage) as w:
            p=w.page
            row=p.locator(".mv9-task-section .wish-row").filter(has_text=req["original"][:14])
            expect(row).to_contain_text(req["title"],timeout=90000)
            record["browser"]=b.version
            record["card"]=row.inner_text().splitlines()
            shot(p,out/"01-card.png")
            assert p.evaluate("async()=> (await fetch('/api/stage-e/integration',{cache:'no-store'})).json()")["liveDispatch"] is False
            assert not w.failures and w.posts==["launch"]
            print("Resumed personal desktop",record["card"][-1],flush=True)
            (out/"resumed.json").write_text(json.dumps(record,indent=2,ensure_ascii=False)+"\n")
            begin=monotonic()
            expect(row).to_contain_text(f"第 {round_number} 轮 · 已允许接收回件。修改已送审",timeout=1800000)
            assert not w.failures and w.posts==["launch"] and not w.reads
            assert not (detail/"approved-plan.json").exists()
            trial=read_json(detail/f"trial-{round_number}.json")
            packet=project/"work/private/trial-requests"/(trial+".json")
            assert sha256(packet.read_bytes()).hexdigest()==trial
            d=read_json(packet)
            assert d["goal"]==goal and d["original"]==req["original"] and d["round"]==round_number
            assert d["sources"]==read_json(base/"zm16-before.json")["originals"]
            record.update(trial=trial,round=round_number,observedMs=round((monotonic()-begin)*1000),
                          trialCard=row.inner_text().splitlines())
            shot(p,out/"02-trial.png")
            if row.get_attribute("aria-expanded")=="false":row.click()
            button(p,"查看讨论").click()
            box=p.locator(".discussion")
            expect(box).to_contain_text(req["original"])
            line=box.get_by_role("region",name=req["title"],exact=True)
            expect(button(line,"核对原工程")).to_be_visible(timeout=90000)
            record["details"]=line.inner_text().splitlines()
            status=w.follow[-1].json()
            assert status["blocked"]==0 and len(status["items"])==1
            item,=status["items"]
            assert item["title"]==req["title"] and item["id"]==project.parent.name and not item["changed"]
            record["phase"]=item["phase"]
            assert not w.failures and not w.reads and w.posts==["launch"]
            record["posts"]=w.posts
            shot(p,out/"03-idea.png")
    finally:
        b.close()
record["after"]=run(app,"orders","--data",project)
assert len(record["after"]["goals"])==1 and not (detail/"acceptance.json").exists()
(out/"result.json").write_text(json.dumps(record,indent=2,ensure_ascii=False)+"\n")
print(record["before"],record["phase"],record["details"],record["after"],flush=True)
