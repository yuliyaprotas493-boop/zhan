"""Old local text desk input without a selected source note, no queue dispatch or signatures."""
from pathlib import Path
import sys,os,json,secrets,tempfile
from contextlib import redirect_stderr
from unittest.mock import patch

assert len(sys.argv)==3
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_orders import (app,seal,base,NS,ws,di,project_server,browser_launch,no_browser,body,
    _publish,Refusal,ledger,project_follow_up,pc,sample,originals)
from check_recovery import reappoint

def run():
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"private"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        visits=0
        info={}
        data=slot=None
        def handle(host,root,port,*,open_browser,link,desktop):
            nonlocal visits,data,slot
            visits+=1
            assert visits<=3
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            desktop.mark_started()
            server=NS(stage_e_project_host=host,server_port=25000+visits,stage_e_hub=NS(publish=lambda _:None))
            with desktop.active(server,host,False,False):
                cur=server.desktop_turn
                assert not cur.continuations.journal.exists()
                if visits==1:
                    assert cur.personal
                    people=cur.handle(ws.ROUTE+"/programs",dict(session=cur.session))
                    files,contents=body(originals)
                    form=dict(title="本机直接输入",orders=2,files=files,**people)
                    preview=cur.handle(ws.ROUTE+"/preview",dict(form=form))
                    assert not cur.shelf.root.exists()
                    step=cur._prepare("create",dict(form=form,contents=contents,preview=preview["preview"]))
                    slot,data=step.plan["id"],step.data
                    assert step.commission is None
                    desktop.pending=step
                    return
                if visits==2:
                    assert not cur.personal and "focusGoal" not in cur.info
                    assert host.changes.commissioned and host.changes.local_text
                    assert host.changes.config["calls"]==0 and not hasattr(host,"auto_flow")
                    assert not any(ledger(data).values()) and not pc.mandates(data)
                    info["opened_empty"]=True
                    service=host.workbench.text_service
                    read=service.originals
                    register=di._register
                    ref=tx=None
                    def stage(manager,db,*a,**kw):
                        nonlocal ref,tx
                        assert kw.get("check_source") is None
                        ref=register(manager,db,*a,**kw)
                        assert db.in_transaction and db.execute("SELECT COUNT(*) FROM development_orders").fetchone()[0]==1
                        tx=db
                        return ref
                    def change():
                        if tx is not None and not info.get("term_changed"):
                            assert tx.in_transaction
                            reappoint(host.changes)
                            info["term_changed"]=True
                        return read()
                    def submit(key):
                        return host.submit_text(sample["wish"],request_id=key)
                    with patch.object(di,"_register",stage),patch.object(service,"originals",change):
                        try: submit("desk-failed")
                        except Refusal as ex: info["refused"]=type(ex).__name__
                        else: raise AssertionError("direct confirmation accepted superseded terms")
                    assert info["term_changed"] and ref is not None
                    assert not list((data/"work/goals").glob("g-*")) and not pc.mandates(data)
                    info["unlinked_content_record"]=int((data/"work/records"/ref).is_file())
                    info["rollback"]=ledger(data)
                    assert not any(info["rollback"].values())
                    goal=submit("desk-confirmed")["id"]
                    assert host.changes.mandate(goal)["body"]["text"]==sample["wish"]
                    assert submit("desk-confirmed")["id"]==goal and submit("desk-repeat")["id"]==goal
                    assert len(pc.mandates(data))==1 and ref not in pc.mandates(data).values()
                    desktop.pending=cur._prepare("return",dict(session=cur.session))
                    return
                assert cur.personal and not cur.info.get("unavailable")
                assert project_follow_up.listing(cur)==dict(items=[],blocked=0)
                snapshot=ledger(data)
                assert snapshot==dict(development_orders=1,requests=1,development_pending=0,development_retries=1)
                view=cur.shelf.inspect(slot)
                assert view["remaining"]==1
                assert not list(data.rglob("order-1.json")) and not list(data.rglob("acceptance.json"))
                info.update(ledger=snapshot,remaining=view["remaining"],duplicate_same_goal=True,no_topic_transferred=True)
        with patch.object(project_server,"serve_workspace",handle),patch.object(browser_launch,"launch_browser",no_browser), \
             open(os.devnull,"w") as sink,redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        assert "remaining" in info and seal.intact(full=True)
        print(json.dumps(info,sort_keys=True),flush=True)

if __name__=="__main__": run()
