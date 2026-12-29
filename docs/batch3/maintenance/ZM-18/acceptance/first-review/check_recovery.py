"""First confirmation, interrupted submission, explicit handoffs, old intake and idempotent recovery."""
from pathlib import Path
import sys,os,json,secrets,tempfile
from contextlib import redirect_stderr,ExitStack
from unittest.mock import patch

assert len(sys.argv)==3
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_orders import (app,seal,base,NS,ws,cc,project_server,browser_launch,no_browser,body,
    tp,sample,originals,expected,project_shelf,_publish,Refusal,di,ledger,project_follow_up,pc)
from members.office import change_office,office

def reappoint(manager):
    first=manager.assigned_team()["engineering"]
    who=first["holder"]
    for action, extra in (("release", {}), ("appoint", dict(seatId="core.engineering"))):
        change_office(manager.registry, who, dict(action=action, requestId="audit-"+action,
                    version=office(manager.registry,who)["version"], **extra), authorize=manager.check)
    current=manager.assigned_team()["engineering"]
    assert current["holder"]==first["holder"] and current["term"]!=first["term"]

def run():
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"private"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        submit=cc.submit
        register=di._register
        reports=[]
        prior_previews=[]
        slot=data=source=consent=goal=None
        visits=0
        plan=("same-person-new-term","discussion-revoked","seal-unavailable","post-commit-interruption")
        def operation(cur,step):
            nonlocal goal
            assert cur.host.changes.local_text and cur.host.changes.config["calls"]==0
            assert not hasattr(cur.host,"auto_flow")
            name=plan[len(reports)]
            entry=dict(case=name,creating=step.commission.first)
            reports.append(entry)
            assert step.commission.first==(len(reports)==1)
            with ExitStack() as stack:
                if name=="same-person-new-term":
                    reappoint(cur.host.changes)
                    entry["same_holder_changed_term"]=True
                elif name in ("discussion-revoked","seal-unavailable"):
                    def late(manager,db,*args,**kw):
                        value=register(manager,db,*args,**kw)
                        assert db.in_transaction
                        assert db.execute("SELECT COUNT(*) FROM development_pending").fetchone()[0]==1
                        entry["staged"]=1
                        if name=="discussion-revoked":
                            marker=profile/"desk/DELIBERATIONS_REVOKED"
                            marker.touch(exist_ok=False)
                            stack.callback(marker.unlink)
                        else:
                            stack.enter_context(patch.object(type(seal),"intact",return_value=False))
                        return value
                    stack.enter_context(patch.object(di,"_register",late))
                elif name=="post-commit-interruption":
                    def interrupt(manager,gid,ref):
                        nonlocal goal
                        goal=gid
                        view=ledger(data)
                        assert view["development_orders"]==view["requests"]==view["development_pending"]==1
                        entry["after_commit"]=view
                        raise OSError("synthetic interruption before mandate publication")
                    stack.enter_context(patch.object(di,"_project",interrupt))
                try: result=submit(cur,step)
                except (ValueError,OSError,Refusal) as ex:
                    entry["reason"]=type(ex).__name__
                    raise
                raise AssertionError("unexpectedly submitted "+name)
        def denied(fn):
            try: fn()
            except (Refusal,ValueError,OSError): return True
            raise AssertionError("expected refusal")
        def handle(host,root,port,*,open_browser,link,desktop):
            nonlocal visits,slot,data,source,consent
            visits+=1
            assert visits<=11
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            desktop.mark_started()
            server=NS(stage_e_project_host=host,server_port=23000+visits,stage_e_hub=NS(publish=lambda _:None))
            with desktop.active(server,host,False,False):
                cur=server.desktop_turn
                def action(kind,payload): return cur.handle(ws.ROUTE+"/commissions/"+kind,payload)
                if visits==1:
                    assert cur.personal
                    note=host.deliberations.record("",dict(requestId="sample",text=sample["wish"]))
                    source=dict(topicId=note["id"],revision=note["revision"])
                    people=cur.handle(ws.ROUTE+"/programs",dict(session=cur.session))
                    meta,contents=body(originals)
                    intent=dict(source,session=cur.session,form=dict(title="公开说明书",orders=2,files=meta,**people),
                                contents=contents)
                    offer=action("prepare",intent)
                    assert offer["textPlan"]==expected and offer["creating"] is True
                    consent=dict(intent,preview=offer["project"]["preview"])
                    step=cur._prepare("commissions/create",consent)
                    slot,data=step.plan["id"],step.data
                    assert not (data/"work").exists()
                    try: cur._prepare("commissions/create",consent)
                    except project_shelf.ProjectExists: pass
                    else: raise AssertionError("duplicate first confirmation")
                    assert len(cur.shelf.list()["items"])==1
                    desktop.pending=step
                    return
                if not cur.personal:
                    assert visits==10 and goal and len(reports)==4
                    assert "focusGoal" not in cur.info
                    assert host.changes.mandate(goal)["body"]["text"]==sample["wish"]
                    assert len(pc.mandates(data))==1
                    assert ledger(data)["development_pending"]==0
                    desktop.pending=cur._prepare("return",dict(session=cur.session))
                    return
                assert not cur.continuations.journal.exists() and not list(data.rglob("order-1.json"))
                assert not list(data.rglob("acceptance.json"))
                assert denied(lambda:cur._prepare("commissions/create",consent))
                assert denied(lambda:cur._prepare("commissions/create",dict(consent,session=cur.session)))
                choice=dict(source,session=cur.session)
                existing=dict(choice,id=slot)
                status=action("projects",choice)
                assert not status["blocked"] and len(status["items"])==1
                item=status["items"][0]
                assert item["id"]==slot and not action("engineering/projects",choice)["items"]
                snapshot=ledger(data)
                view=cur.shelf.inspect(slot)
                links=project_follow_up.listing(cur)
                values=dict(ledger=snapshot,remaining=view["remaining"],links=len(links["items"]),blocked=links["blocked"])
                assert item["remaining"]==view["remaining"] and snapshot["development_retries"]==0
                if visits==11:
                    assert not cur.info.get("unavailable")
                    assert links["blocked"]==0 and len(links["items"])==1
                    row=links["items"][0]
                    assert row["topicId"]==source["topicId"] and row["id"]==slot and not row["changed"]
                    assert item["assigned"] is True and view["remaining"]==1
                    assert snapshot["requests"]==snapshot["development_orders"]==1
                    assert snapshot["development_pending"]==0 and len(pc.mandates(data))==1
                    assert denied(lambda:action("preview",existing))
                    reconnect=cur._prepare("reopen",dict(id=slot,preview=view["preview"],link=row["link"]))
                    assert reconnect.focus==goal and reconnect.data==data
                    reports.append(dict(case="reopened",same_goal=True,**values))
                    return
                assert cur.info.get("unavailable") is True
                entry=reports[-1]
                entry.update(values)
                print(json.dumps(entry,sort_keys=True),flush=True)
                for stale in prior_previews:
                    assert denied(lambda:cur._prepare("commissions/open",dict(existing,preview=stale)))
                if entry["case"]=="post-commit-interruption":
                    assert goal and snapshot==entry["after_commit"]
                    assert links["blocked"]==1 and not links["items"]
                    assert item["assigned"] is True and view["remaining"]==1
                    assert denied(lambda:action("preview",existing))
                    desktop.pending=cur._prepare("reopen",dict(id=slot,preview=view["preview"]))
                    return
                assert not any(snapshot.values()) and view["remaining"]==2 and not item["assigned"]
                assert not links["blocked"] and not links["items"]
                offer=action("preview",existing)
                assert "creating" not in offer and "receivePreview" not in offer and offer["textPlan"]==expected
                prior_previews.append(offer["project"]["preview"])
                desktop.pending=cur._prepare("commissions/open",dict(existing,preview=prior_previews[-1]))
        with patch.object(project_server,"serve_workspace",handle),patch.object(browser_launch,"launch_browser",no_browser), \
             patch.object(cc,"submit",operation),open(os.devnull,"w") as sink,redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        assert len(reports)==5 and seal.intact(full=True)
        print(json.dumps(reports[-1],sort_keys=True),flush=True)

if __name__=="__main__": run()
