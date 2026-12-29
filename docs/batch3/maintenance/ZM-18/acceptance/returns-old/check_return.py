"""Offline, disposable installed project. No listener, no artificial signatures and no acceptance."""
from base64 import b64encode
from contextlib import closing,contextmanager,redirect_stderr,redirect_stdout
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from zipfile import ZipFile
from time import monotonic
from threading import Event, Lock
from collections import Counter
import os,sys,tempfile,runpy,sqlite3,json

assert __debug__ and sys.flags.isolated and len(sys.argv)==2
base=Path(os.environ["ZHAN_AUDIT_DIR"]).resolve(strict=True)
assert base.is_dir() and base.stat().st_uid==os.getuid() and not base.stat().st_mode & 0o077
kit=Path(sys.argv[1]).resolve(strict=True)
tempfile.tempdir=str(base)
os.environ.update(HOME=str(base),TMPDIR=str(base),XDG_DATA_HOME=str(base))
app=runpy.run_path(str(kit/"start.py"))
seal=app["boot"]()
assert seal.intact(full=True)
from stage_e import routes,workspace_switch as ws,project_server,browser_launch,text_programs as tp
from stage_e import owner_return as returns,work_site,project_follow_up,development_intake as di
from stage_e.planner import REPO
assert REPO==seal.root==kit
out=sys.stdout
def emit(**kw): print(json.dumps(kw,sort_keys=True),file=out,flush=True)
emit(**seal.identity())
def hashbytes(raw): return sha256(raw).hexdigest()
def load(p): return json.loads(p.read_bytes())

old="草稿箱"
first="待整理"
reworked="待校对"
ask='把“'+old+'”改成“'+first+'”。'
reason='把“'+old+'”改成“'+reworked+'”。'
unchanged="notes/附录.txt"
samples={"使用说明.md":("# "+old+"\n打开"+old+"。\n").encode(),
         "菜单.json":('{"label":"'+old+'","enabled":true}\n').encode(),
         unchanged:"保持原样\r\n".encode()}
queries=("requests","development_orders","development_returns","development_pending","development_retries","development_reuse")
def counts(db):
    return {name:db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0] for name in queries}
@contextmanager
def ledger(data):
    f=data/"work/goals/.requests.sqlite3"
    with closing(sqlite3.connect(f.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        yield db

def snapshot(root):
    return {p.name:hashbytes(p.read_bytes()) for p in (root/"records").iterdir() if p.is_file()}

def files_equal(data):
    for key,raw in samples.items():
        source=data/"samples"/key
        other=data.parent/"reference/samples"/key
        assert not source.samefile(other) and source.read_bytes()==other.read_bytes()==raw

def no_accept(data):
    assert not list((data/"work/goals").glob("g-*/acceptance.json"))

def get_view(host,gid):
    status,row,_=routes.get(host.workbench,routes.PREFIX+"/workspaces/"+gid)
    assert status==200 and row["id"]==gid
    assert row["projectDelivery"]["verified"] and not row["projectDelivery"]["accepted"]
    return row

def verification(host,gid,word,step,activity,roles):
    wb=host.workbench
    directory=wb.gdir(gid)
    report=directory/"verification-report.json"
    deadline=monotonic()+900
    while True:
        if report.is_file():
            check=load(report)
            if check["verdict"]!="PENDING": break
        if monotonic()>=deadline:
            observed=[p for p in ("order-1.json","trial-1.json","meta.json","verification-report.json",
                "development-paused","development-stop.json") if (directory/p).is_file()]
            emit(step=step,timeout=True,observed=observed)
            raise AssertionError("installed delivery timed out")
        activity.wait(1.5)
        activity.clear()
    assert check["verdict"]=="PASS",check["verdict"]
    assert all(check[k] is True for k in ("automaticDeliveryCheck","task_passed","integrity_passed"))
    assert seal.matches(check) and seal.intact(full=True)
    assert (directory/"trial-1.json").is_file() and not (directory/"acceptance.json").exists()
    goal=host.changes.mandate(gid)
    assert goal["body"]["text"]==ask
    if step=="rework":
        assert goal["afterReturn"]["reason"]==reason
    else:
        assert "afterReturn" not in goal
    cap=load(directory/"meta.json")["capsule"]["integrity"]
    assert check["verifiedCapsule"]==cap
    trial=host.plan(load(directory/"approved-plan.json"))["trial"]
    code,archive,kind=routes.post(wb,routes.PREFIX+"/workspaces/"+gid+"/trial-copy",
                                   dict(capsuleSha256=cap,trial=trial))
    assert code==200 and kind=="application/zip",("trial-copy",code)
    with ZipFile(BytesIO(archive)) as data:
        assert sorted(data.namelist())==sorted("project/"+k for k in samples)
        for k,raw in samples.items():
            assert data.read("project/"+k)==raw.replace(old.encode(),word.encode())
    assert get_view(host,gid)["projectDelivery"]["ownerReturn"]["status"]=="available"
    assert roles["engineer"]>0 and roles["reviewer"]>0
    emit(step=step,verdict="PASS",task=True,integrity=True,automatic=True,package=True,
         changed_files=2,unchanged_files=1,trial_copy_checked=True,first_party_program_calls=dict(roles),
         accepted=False,request="initial" if word==first else "revision")
    return cap

def references(data,failed):
    root=data/"work"
    result={}
    with ledger(data) as db:
        for label,ref in failed.items():
            if label=="mandate":
                n=db.execute("SELECT COUNT(*) FROM development_orders WHERE mandate=?",(ref,)).fetchone()[0]
                pending=db.execute("SELECT COUNT(*) FROM development_pending WHERE mandate=?",(ref,)).fetchone()[0]
                pointers=sum(load(p)==ref for p in (root/"goals").glob("g-*/mandate.json"))
            else:
                n=db.execute("SELECT COUNT(*) FROM development_returns WHERE receipt=?",(ref,)).fetchone()[0]
                pending=db.execute("SELECT COUNT(*) FROM requests WHERE request=?",("return."+ref,)).fetchone()[0]
                pointers=sum(load(p)==ref for p in (root/"goals").glob("g-*/owner-return.json"))
            result[label]=dict(file=int((root/"records"/ref).is_file()),registry=n,pending_or_request=pending,pointers=pointers)
    return result

def interrupt_return(host,gid,data,command):
    root=data/"work"
    manager=host.changes
    service=host.workbench.text_service
    read=service.originals
    commit=returns._commit
    register=di._register
    stay=data.parent/"reference"/"samples"/unchanged
    hold=data.parent.parent.parent/"withheld.tmp"
    assert not hold.exists() and stay.read_bytes()==samples[unchanged]
    staged=dbref=before=after=next_goal=None
    failed={}
    flags={}
    def capture_commit(*a,**kw):
        nonlocal before,after
        assert before is None
        before=snapshot(root)
        try: return commit(*a,**kw)
        finally: after=snapshot(root)
    def capture_stage(m,db,*a,**kw):
        nonlocal dbref
        value=register(m,db,*a,**kw)
        assert m is manager and db.in_transaction and kw["after_return"]["reason"]==reason
        dbref=db
        return value
    def withhold():
        nonlocal staged,next_goal
        if dbref is not None and staged is None:
            assert dbref.in_transaction
            staged=counts(dbref)
            assert staged["development_orders"]==staged["requests"]==2 and staged["development_returns"]==1
            receipt,next_goal=dbref.execute("SELECT receipt,successor FROM development_returns WHERE goal=?",(gid,)).fetchone()
            mandate=dbref.execute("SELECT mandate FROM development_orders WHERE goal=?",(next_goal,)).fetchone()[0]
            failed.update({"owner-return":receipt,"mandate":mandate})
            assert next_goal!=gid
            stay.rename(hold)
            flags["injected"]=True
        return read()
    try:
        with patch.object(returns,"_commit",capture_commit),patch.object(di,"_register",capture_stage), \
             patch.object(service,"originals",withhold):
            status,_,_=routes.post(host.workbench,routes.PREFIX+"/workspaces/"+gid+"/return",command)
    finally:
        if hold.exists(): hold.rename(stay)
    assert flags.get("injected") and before is not None and after is not None
    assert status==409,("interrupted status",status)
    assert all(after.get(k)==v for k,v in before.items())
    delta=after.keys()-before.keys()
    assert not (delta-set(failed.values()))
    assert not any(k in before for k in failed.values())
    receipt=failed["owner-return"]
    mandate=failed["mandate"]
    if receipt in delta:
        record=work_site.record(root,"owner-return",receipt)
        assert record["reason"]==reason and record["successor"]==next_goal and record["binding"]["goal"]==gid
        assert record["mandate"]==load(root/"goals"/gid/"mandate.json")
    if mandate in delta:
        record=work_site.record(root,"mandate",mandate)
        assert record["goal"]==next_goal and record["afterReturn"]["reason"]==reason
        assert record["afterReturn"]["receipt"]==receipt and record["afterReturn"]["goal"]==gid
        assert record["body"]["text"]==ask and record["body"]["requestId"]=="return."+receipt
    assert not (root/"goals"/gid/"owner-return.json").exists() and not (root/"goals"/next_goal).exists()
    no_accept(data)
    with ledger(data) as db:
        restored=counts(db)
        assert di.remaining(manager,db)==1 and not returns._decision(db,root/"goals",gid)
    assert restored==dict(zip(queries,(1,1,0,0,0,0)))
    assert get_view(host,gid)["projectDelivery"]["ownerReturn"]==dict(status="available",remaining=1)
    refs=references(data,failed)
    assert all(not any(row[k] for k in ("registry","pending_or_request","pointers")) for row in refs.values())
    emit(step="interrupted",status=status,staged=staged,after=restored,remaining=1,original_available=True,
         accepted=False,new_objects=len(delta),changed_preexisting=0,related=refs,successor_folder=False,
         internal_links_checked=bool(receipt in delta and mandate in delta))
    return failed,next_goal

@contextmanager
def no_browser(server,host,enabled,*,link=False,handoff=None):
    if handoff: handoff("in-process-only")
    yield

def main():
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"personal"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        visits=0
        data=slot=gid=successor=note=command=failed=rejected_goal=retry_ref=None
        calls={}
        lock=Lock()
        native=tp.Launcher.invoke
        def observe(engine,role,operation,**options):
            if operation=="work":
                with lock:
                    calls.setdefault(options["goal"],Counter())[role]+=1
            return native(engine,role,operation,**options)
        class LocalOnly:
            def __init__(self,addr,handler):
                nonlocal visits
                visits+=1
                assert visits<=7 and addr[0]=="127.0.0.1"
                self.server_port=27000+visits
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def serve_forever(self):
                nonlocal data,slot,gid,successor,note,command,failed,rejected_goal,retry_ref
                cur=self.desktop_turn
                host=self.stage_e_project_host
                wb=host.workbench
                assert cur.personal==(visits%2==1) and wb is self.stage_e
                code,info,_=routes.get(wb,routes.PREFIX+"/integration")
                assert code==200 and info["liveDispatch"] is False
                assert not cur.continuations.journal.exists()
                if visits==1:
                    note=host.deliberations.record("",dict(requestId="first",text=ask))
                    assert note.get("textRevisionReady")
                    pair=cur.handle(ws.ROUTE+"/programs",dict(session=cur.session))
                    assert pair["engineer"]["public_key"]!=pair["reviewer"]["public_key"]
                    assert pair["engineer"]["family"]=="rust-text-edit-v1"
                    assert pair["reviewer"]["family"]=="python-text-check-v1"
                    files=[dict(path=k,size=len(v),sha256=hashbytes(v)) for k,v in samples.items()]
                    contents=[b64encode(v).decode() for v in samples.values()]
                    form=dict(title="说明书返工复测",orders=2,files=files,**pair)
                    intent=dict(session=cur.session,topicId=note["id"],revision=note["revision"],form=form,contents=contents)
                    preview=cur.handle(ws.ROUTE+"/commissions/prepare",intent)
                    assert preview["textPlan"]==dict(before=old,after=first,matches={"使用说明.md":2,"菜单.json":1})
                    assert not cur.shelf.root.exists()
                    shift=cur._prepare("commissions/create",dict(intent,preview=preview["project"]["preview"]))
                    data=shift.data
                    slot=shift.plan["id"]
                    files_equal(data)
                    emit(step="confirmed",local=True,liveDispatch=False,files=3,matches=[2,1,0],
                         independent_programs=True,initial_quota=2)
                    desktop.pending=shift
                    return
                no_accept(data)
                files_equal(data)
                if cur.personal:
                    assert not cur.info.get("unavailable")
                    view=cur.shelf.inspect(slot)
                    assert view["remaining"]==(1 if visits==3 else 0)
                    assert len(cur.shelf.list()["items"])==1
                    with ledger(data) as db:
                        after=counts(db)
                        assert after==dict(zip(queries,(1,1,0,0,0,0) if visits==3 else (2,2,1,0,0,0)))
                    refs=references(data,failed)
                    assert not (data/"work/goals"/rejected_goal).exists()
                    assert all(not any(x[k] for k in ("registry","pending_or_request","pointers")) for x in refs.values())
                    emit(step={3:"before-explicit-retry",5:"after-rework",7:"reopened"}[visits],related=refs,
                          remaining=view["remaining"],ledger=after,accepted=False)
                    if visits<7:
                        desktop.pending=cur._prepare("reopen",dict(id=slot,preview=view["preview"]))
                    return
                assert host.changes.config["calls"]==0 and host.changes.local_text
                assert hasattr(host,"auto_flow") and hasattr(wb,"text_service")
                assert wb.personal_intake.data==data
                activity=Event()
                wb.listeners.append(lambda *a,**kw:activity.set())
                def check_returned():
                    with ledger(data) as db:
                        assert counts(db)==dict(zip(queries,(2,2,1,0,0,0)))
                        receipt,record=returns._decision(db,wb.root,gid)
                        assert receipt==retry_ref and receipt!=failed["owner-return"] and record["reason"]==reason
                        assert record["successor"]==successor and successor!=rejected_goal
                        assert load(wb.gdir(gid)/"owner-return.json")==receipt
                        revision=host.changes.mandate(successor)
                        assert revision["afterReturn"]["receipt"]==receipt and revision["afterReturn"]["goal"]==gid
                        returns.check_revision(db,wb.root,revision)
                        assert not returns._decision(db,wb.root,successor)
                        assert di.remaining(host.changes,db)==0
                    assert {p.name for p in wb.root.glob("g-*")}=={gid,successor}
                    old_view=get_view(host,gid)["projectDelivery"]["ownerReturn"]
                    assert old_view["status"]=="returned" and old_view["nextGoal"]==successor
                    assert get_view(host,successor)["projectDelivery"]["ownerReturn"]==dict(status="available",remaining=0)
                    no_accept(data)
                    files_equal(data)
                if visits==2:
                    gid=cur.info["focusGoal"]
                    assert {p.name for p in wb.root.glob("g-*")}=={gid}
                    cap=verification(host,gid,first,"initial",activity,calls.setdefault(gid,Counter()))
                    command=dict(action="revise",capsuleSha256=cap,reason=reason)
                    failed,rejected_goal=interrupt_return(host,gid,data,command)
                elif visits==4:
                    assert {p.name for p in wb.root.glob("g-*")}=={gid}
                    assert get_view(host,gid)["projectDelivery"]["ownerReturn"]==dict(status="available",remaining=1)
                    status,row,_=routes.post(wb,routes.PREFIX+"/workspaces/"+gid+"/return",dict(command))
                    assert status==200,("retry",status)
                    successor=row["projectDelivery"]["ownerReturn"]["nextGoal"]
                    retry_ref=load(wb.gdir(gid)/"owner-return.json")
                    assert successor not in (gid,rejected_goal)
                    emit(step="explicit-retry",status=status,fresh_successor=True)
                    verification(host,successor,reworked,"rework",activity,calls.setdefault(successor,Counter()))
                    check_returned()
                else:
                    assert visits==6
                    check_returned()
                desktop.pending=cur._prepare("return",dict(session=cur.session))
        with patch.object(project_server,"QuietServer",LocalOnly),patch.object(browser_launch,"launch_browser",no_browser), \
             patch.object(tp.Launcher,"invoke",observe),open(os.devnull,"w") as sink,redirect_stderr(sink),redirect_stdout(sink):
            desktop.run(args,seal,app["serve"])
        assert visits==7 and seal.intact(full=True)
        emit(step="complete",accepted=False,same_project=True,return_recorded=1,distinct_deliveries=2,
             liveDispatch=False,model_budget=0,package_intact=True)

if __name__=="__main__": main()
