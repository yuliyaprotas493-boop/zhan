"""Personal side of an active local project. Read-only checks, never start the project."""
from test_zhan_project_switch import session, sync_playwright, button, shot, expect, run, read_json
from test_zhan_idea_followup_candidate import PersonalPage
from pathlib import Path
import json, sys, os
os.umask(0o077)
base=Path(__file__).resolve().parent
name=sys.argv[1]
rev=sys.argv[2] if len(sys.argv)>2 else "628a07ac"
out=base/name
out.mkdir()
home=base/"zm11-work"
app=base/f"zhan-project-{rev}/zhan-project/start.py"
req=read_json(base/"zm11-opening2/sent.json")
project,=(home/".local/share/zhan").glob("zhan-projects-*/*/project")
goal=req["goal"]
detail=project/"work/goals"/goal
record=dict(revision=run(app,"check")["revision"],before=run(app,"orders","--data",project),desktop={},goal=goal)
assert not (detail/"acceptance.json").exists()
assert read_json(detail/"order-1.json")==req["ticket"]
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
            shot(p,out/"02-idea.png")
    finally:
        b.close()
record["after"]=run(app,"orders","--data",project)
assert len(record["after"]["goals"])==1 and not (detail/"acceptance.json").exists()
(out/"result.json").write_text(json.dumps(record,indent=2,ensure_ascii=False)+"\n")
print(record["before"],record["phase"],record["details"],record["after"],flush=True)
