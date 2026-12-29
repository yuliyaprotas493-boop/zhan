"""Read the same project under the existing shared handoff lock. No server or reviewer."""
from pathlib import Path
import sys,json
from runpy import run_path
base=Path(__file__).resolve().parent
sha=sys.argv[1]
kit=base/("zhan-project-"+sha)/"zhan-project"
app=run_path(str(kit/"start.py"))
seal=app["boot"]()
from stage_e.work_site import command,Site
from verification.review_context import pending_review,usage
assert seal.root==kit
project,=(base/"zm16-work/.local/share/zhan").glob("zhan-projects-*/*/project")
goal=json.loads((base/"zm16-opening/sent.json").read_text())["goal"]
print("verified",seal.identity(),flush=True)
with command(project,goal):
    site=Site(project,goal)
    folder=site.private/"trial-requests"
    _,raw=site.trial(1)
    held,assigned,joint=pending_review(folder,raw,site.reviewer)
    assert held and not (assigned or joint)
    assert "additional" in held and usage(held,1)["calls"]==2
    assert not (site.folder/"acceptance.json").exists()
    assert not (site.folder/"decision-1.json").exists()
    print("fields",sorted(held),"usage",usage(held,1),flush=True)
    progress=site.pending_progress()
    site.current()
    assert progress==dict(round=1,step="reviewHeld")
    print(progress,flush=True)
