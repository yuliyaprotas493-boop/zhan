"""Installed, temporary first-use intake checks, without serving HTTP or executing the work queue."""
from base64 import b64encode
from contextlib import closing,contextmanager,redirect_stderr
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import os,sys,tempfile,runpy,subprocess,json,sqlite3,itertools,secrets

if not __debug__ or not sys.flags.isolated: raise SystemExit("Use python3 -IB")
base=Path(os.environ["ZHAN_AUDIT_DIR"]).resolve(strict=True)
assert base.is_dir() and base.stat().st_uid==os.getuid() and not base.stat().st_mode & 0o077
tempfile.tempdir=str(base)
os.environ.update(HOME=str(base),TMPDIR=str(base),XDG_DATA_HOME=str(base))
kit=Path(sys.argv[1]).resolve(strict=True)
repo=Path(sys.argv[2]).resolve(strict=True)
cases=tuple(sys.argv[3:])
for name in json.loads((kit/"manifest.json").read_bytes())["binaries"]:
    assert os.access(kit/name,os.X_OK)
app=runpy.run_path(str(kit/"start.py"))
seal=app["boot"]()
assert seal.intact(full=True)
print(json.dumps(seal.identity(),sort_keys=True),flush=True)
from stage_e import project_server,workspace_switch as ws,project_shelf,project_follow_up
from stage_e import project_commission as cc,development_intake as di,browser_launch
from stage_e import text_programs as tp,project_continuation as pc
from stage_e.local_project import _publish
from batch2_protocol import Refusal

def git(rev,path):
    return subprocess.check_output(["git","--no-optional-locks","-C",str(repo),"show",rev+":"+path])
def sha(data): return sha256(data).hexdigest()
def body(files):
    return [dict(path=name,size=len(raw),sha256=sha(raw)) for name,raw in files.items()], \
        [b64encode(raw).decode("ascii") for raw in files.values()]
baseline="d835f7422de438bc3fedb5a1ecad5baf85ceb10c"
sample=json.loads(git(baseline,"docs/batch3/maintenance/ZM-10/acceptance/materials.json"))
originals={name:git(sample["revision"],obj["path"]) for name,obj in sample["files"].items()}
for k,v in originals.items():
    assert sha(v)==sample["files"][k]["original"]
    assert sha(v.replace(sample["before"].encode(),sample["after"].encode()))==sample["files"][k]["expected"]
assert originals["README.md"].count(sample["before"].encode())==1
assert sample["before"].encode() not in originals["maintenance/README.md"]
expected=dict(before=sample["before"],after=sample["after"],matches={"README.md":1})

def ledger(data):
    path=data/"work/goals/.requests.sqlite3"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        return {k:db.execute("SELECT COUNT(*) FROM "+k).fetchone()[0]
                for k in ("development_orders","requests","development_pending","development_retries")}

@contextmanager
def no_browser(server,host,enabled,*,link=False,handoff=None):
    if handoff: handoff("in-process")
    yield

def check_once(case):
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"private"
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        turns=itertools.count()
        report=dict(case=case)
        run=cc.submit
        register=di._register
        data=slot=None
        state={}
        def operation(current,prior):
            if case not in ("withdraw-reference","withdraw-source","stop-review","stop-edit"):
                return run(current,prior)
            if case in ("withdraw-reference","withdraw-source"):
                root=data.parent/"reference" if case=="withdraw-reference" else data
                target=root/"samples/maintenance/README.md"
                hold=home/"withheld"
            else:
                role="reviewer" if case=="stop-review" else "engineer"
                target=tp.location(profile)/role/"STOP"
                hold=None
            def before_commit(manager,db,*a,**kw):
                value=register(manager,db,*a,**kw)
                assert db.in_transaction
                staged=db.execute("SELECT COUNT(*) FROM development_pending").fetchone()[0]
                assert staged==1
                report["staged"]=staged
                if hold:
                    assert sha(target.read_bytes())==sample["files"]["maintenance/README.md"]["original"]
                    target.rename(hold)
                else:
                    target.touch(exist_ok=False)
                return value
            try:
                with patch.object(di,"_register",before_commit):
                    return run(current,prior)
            finally:
                if hold and hold.exists(): hold.rename(target)
                elif not hold and target.exists(): target.unlink()
        def handle(host,root,port,*,open_browser,link,desktop):
            nonlocal data,slot
            turn=next(turns)
            assert turn<4
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            desktop.mark_started()
            server=NS(stage_e_project_host=host,server_port=20000+turn,stage_e_hub=NS(publish=lambda _:None))
            with desktop.active(server,host,False,False):
                current=server.desktop_turn
                if turn==0:
                    assert current.personal and not tp.location(profile).exists()
                    note=host.deliberations.record("",dict(requestId="sample",text=sample["wish"]))
                    assert note["textRevisionReady"] is True
                    selection=dict(session=current.session,topicId=note["id"],revision=note["revision"])
                    assert current.handle(ws.ROUTE+"/commissions/projects",selection)==dict(items=[],blocked=0)
                    assert not tp.location(profile).exists()
                    people=current.handle(ws.ROUTE+"/programs",dict(session=current.session))
                    assert people["engineer"]["public_key"]!=people["reviewer"]["public_key"]
                    files,contents=body(originals)
                    form=dict(title="公开说明书",orders=2,files=files,**people)
                    intent=dict(**selection,form=form,contents=contents)
                    offer=current.handle(ws.ROUTE+"/commissions/prepare",intent)
                    assert offer["creating"] and offer["text"]==sample["wish"] and offer["textPlan"]==expected
                    assert not current.shelf.root.exists() and not current.continuations.journal.exists()
                    report["preview_counts"]=[offer["textPlan"]["matches"].get(k,0) for k in originals]
                    create=dict(intent,preview=offer["project"]["preview"])
                    step=current._prepare("commissions/create",create)
                    slot,data=step.plan["id"],step.data
                    assert not (data/"work").exists()
                    for k,v in originals.items():
                        a,b=data/"samples"/k,data.parent/"reference"/"samples"/k
                        assert not a.samefile(b) and a.read_bytes()==v==b.read_bytes()
                    desktop.pending=step
                    return
                if not current.personal:
                    assert turn==1 and "focusGoal" in current.info
                    gid=current.info["focusGoal"]
                    assert host.changes.mandate(gid)["body"]["text"]==sample["wish"]
                    assert host.changes.local_text and not hasattr(host,"auto_flow")
                    report["focus"]=True
                    desktop.pending=current._prepare("return",dict(session=current.session))
                    return
                assert turn==2
                report["unavailable"]=current.info.get("unavailable",False)
                report["ledger"]=ledger(data)
                report["remaining"]=current.shelf.inspect(slot)["remaining"]
                assert len(pc.mandates(data))==report["ledger"]["development_orders"]==2-report["remaining"]
                assert not current.continuations.journal.exists()
                assert not list(data.rglob("acceptance.json")) and not list(data.rglob("order-1.json"))
                state["done"]=True
        with patch.object(project_server,"serve_workspace",handle),patch.object(browser_launch,"launch_browser",no_browser), \
             patch.object(cc,"submit",operation),open(os.devnull,"w") as sink,redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        assert state.get("done") and seal.intact(full=True)
        print(json.dumps(report,sort_keys=True),flush=True)

for case in cases:
    assert case in ("withdraw-reference","withdraw-source","stop-review","stop-edit","control")
    check_once(case)
