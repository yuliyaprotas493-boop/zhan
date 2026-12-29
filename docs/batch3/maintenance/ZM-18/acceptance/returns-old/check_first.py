"""Independent direct first submission with a transient missing auditor input and real recovery."""
from pathlib import Path
from contextlib import redirect_stderr,redirect_stdout
from unittest.mock import patch
from collections import Counter
from threading import Event,Lock
from base64 import b64encode
from types import SimpleNamespace as NS
import sys,tempfile,os
assert len(sys.argv)==2
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_return import (app,seal,base,tp,ws,di,work_site,routes,project_server,browser_launch,no_browser,
    samples,unchanged,first,ask,emit,load,ledger,queries,counts,snapshot,references,verification,
    hashbytes,files_equal,no_accept,get_view)

def interrupt_first(host,data,home):
    wb=host.workbench
    root=data/"work"
    service=wb.text_service
    register=di._register
    read=service.originals
    dbref=staged=mandate=goal=None
    source=data.parent/"reference"/"samples"/unchanged
    hold=home/"withheld.tmp"
    assert source.read_bytes()==samples[unchanged] and not hold.exists()
    before=snapshot(root)
    def capture(m,db,*a,**kw):
        nonlocal dbref
        assert kw.get("check_source") is None and m is host.changes
        value=register(m,db,*a,**kw)
        assert db.in_transaction
        dbref=db
        return value
    def withhold():
        nonlocal staged,mandate,goal
        if dbref is not None and staged is None:
            assert dbref.in_transaction
            staged=counts(dbref)
            assert staged["requests"]==staged["development_orders"]==1
            goal,mandate=dbref.execute("SELECT goal,mandate FROM development_orders").fetchone()
            source.rename(hold)
        return read()
    try:
        with patch.object(di,"_register",capture),patch.object(service,"originals",withhold):
            status,_,_=routes.post(wb,routes.PREFIX+"/goals",dict(requestId="first-aborted",text=ask))
    finally:
        if hold.exists(): hold.rename(source)
    assert staged is not None and status==409,("direct first refusal",status)
    after=snapshot(root)
    assert all(after.get(k)==v for k,v in before.items())
    delta=after.keys()-before.keys()
    assert delta<={mandate} and mandate not in before
    if mandate in delta:
        doc=work_site.record(root,"mandate",mandate)
        assert doc["goal"]==goal and doc["body"]["text"]==ask
    with ledger(data) as db:
        final=counts(db)
        assert not any(final.values()) and di.remaining(host.changes,db)==2
    assert not list((root/"goals").glob("g-*"))
    no_accept(data)
    failed=dict(mandate=mandate)
    emit(step="interrupted-direct",status=status,staged=staged,after=final,remaining=2,
         accepted=False,new_objects=len(delta),changed_preexisting=0,related=references(data,failed),goal_folders=0)
    return failed,goal

def main():
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"personal"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        visits=0
        data=slot=failed=refused=gid=None
        native=tp.Launcher.invoke
        counter=Counter()
        lock=Lock()
        def observe(engine,role,operation,**options):
            if operation=="work":
                with lock: counter[role]+=1
            return native(engine,role,operation,**options)
        class LocalOnly:
            def __init__(self,addr,handler):
                nonlocal visits
                visits+=1
                assert visits<=7 and addr[0]=="127.0.0.1"
                self.server_port=28000+visits
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def serve_forever(self):
                nonlocal data,slot,failed,refused,gid
                cur=self.desktop_turn
                host=self.stage_e_project_host
                wb=host.workbench
                assert cur.personal==(visits%2==1) and wb is self.stage_e
                code,info,_=routes.get(wb,routes.PREFIX+"/integration")
                assert code==200 and info["liveDispatch"] is False and not cur.continuations.journal.exists()
                if visits==1:
                    pair=cur.handle(ws.ROUTE+"/programs",dict(session=cur.session))
                    assert pair["engineer"]["public_key"]!=pair["reviewer"]["public_key"]
                    assert pair["engineer"]["family"]=="rust-text-edit-v1"
                    assert pair["reviewer"]["family"]=="python-text-check-v1"
                    files=[dict(path=k,size=len(v),sha256=hashbytes(v)) for k,v in samples.items()]
                    contents=[b64encode(v).decode() for v in samples.values()]
                    form=dict(title="直接输入首单复测",orders=2,files=files,**pair)
                    preview=cur.handle(ws.ROUTE+"/preview",dict(form=form))
                    shift=cur._prepare("create",dict(form=form,contents=contents,preview=preview["preview"]))
                    assert shift.commission is None
                    data=shift.data
                    slot=shift.plan["id"]
                    files_equal(data)
                    desktop.pending=shift
                    return
                no_accept(data)
                files_equal(data)
                if cur.personal:
                    view=cur.shelf.inspect(slot)
                    assert not cur.info.get("unavailable") and len(cur.shelf.list()["items"])==1
                    assert view["remaining"]==(2 if visits==3 else 1)
                    with ledger(data) as db:
                        roll=counts(db)
                        assert roll==dict(zip(queries,(0,0,0,0,0,0) if visits==3 else (1,1,0,0,0,0)))
                    related=references(data,failed)
                    assert not (data/"work/goals"/refused).exists()
                    assert all(not any(x[k] for k in ("registry","pending_or_request","pointers")) for x in related.values())
                    emit(step={3:"before-explicit-retry",5:"after-direct",7:"reopened"}[visits],related=related,
                          remaining=view["remaining"],ledger=roll,accepted=False)
                    if visits<7:
                        desktop.pending=cur._prepare("reopen",dict(id=slot,preview=view["preview"]))
                    return
                assert host.changes.config["calls"]==0 and host.changes.local_text
                assert hasattr(host,"auto_flow") and hasattr(wb,"text_service")
                assert wb.personal_intake.data==data and "focusGoal" not in cur.info
                if visits==2:
                    assert not list(wb.root.glob("g-*"))
                    failed,refused=interrupt_first(host,data,home)
                elif visits==4:
                    assert not list(wb.root.glob("g-*")) and not counter
                    activity=Event()
                    wb.listeners.append(lambda *a,**kw:activity.set())
                    status,row,_=routes.post(wb,routes.PREFIX+"/goals",dict(requestId="first-retried",text=ask))
                    assert status==200,("direct retry",status)
                    gid=row["id"]
                    assert gid!=refused
                    emit(step="explicit-retry",status=status,new_goal=True)
                    verification(host,gid,first,"initial",activity,counter)
                else:
                    assert visits==6 and {p.name for p in wb.root.glob("g-*")}=={gid}
                    assert load(wb.gdir(gid)/"mandate.json")!=failed["mandate"]
                    assert get_view(host,gid)["projectDelivery"]["ownerReturn"]==dict(status="available",remaining=1)
                desktop.pending=cur._prepare("return",dict(session=cur.session))
        with patch.object(project_server,"QuietServer",LocalOnly),patch.object(browser_launch,"launch_browser",no_browser), \
             patch.object(tp.Launcher,"invoke",observe),open(os.devnull,"w") as sink,redirect_stderr(sink),redirect_stdout(sink):
            desktop.run(args,seal,app["serve"])
        assert visits==7 and seal.intact(full=True)
        emit(step="complete",accepted=False,same_project=True,distinct_deliveries=1,
             liveDispatch=False,model_budget=0,package_intact=True)

if __name__=="__main__": main()
