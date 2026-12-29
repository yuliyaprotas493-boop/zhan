"""No model and no operation of the separate service. Existing delegate handoff regression."""
from pathlib import Path
import sys,os,json,secrets,tempfile
from contextlib import redirect_stderr
from unittest.mock import patch

assert len(sys.argv)==3
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_orders import (app,seal,base,NS,ws,cc,project_server,browser_launch,no_browser,body,
    tp,_publish,Refusal,ledger,project_follow_up,pc)
from stage_e import engineering

def run():
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"private"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        people={r:engineering.create(home/r,r,"audit-"+r,r+"-fixture") for r in ("engineer","reviewer")}
        visits=0
        info={}
        data=slot=source=confirmation=goal=None
        def handle(host,root,port,*,open_browser,link,desktop):
            nonlocal visits,data,slot,source,confirmation,goal
            visits+=1
            assert visits<=3
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            desktop.mark_started()
            server=NS(stage_e_project_host=host,server_port=24000+visits,stage_e_hub=NS(publish=lambda _:None))
            with desktop.active(server,host,False,False):
                cur=server.desktop_turn
                assert not tp.location(profile).exists() and not (profile/tp.PIN).exists()
                assert not cur.continuations.journal.exists()
                def post(kind,payload): return cur.handle(ws.ROUTE+"/commissions/"+kind,payload)
                if visits==1:
                    assert cur.personal
                    note=host.deliberations.record("",dict(requestId="ordinary",text="把「示例」改为「说明」"))
                    source=dict(topicId=note["id"],revision=note["revision"])
                    meta,contents=body({"src/title.ts":'export const title = "示例";\n'.encode()})
                    intent=dict(source,session=cur.session,form=dict(title="普通受托工程",orders=2,files=meta,**people))
                    preview=post("engineering/prepare",intent)
                    assert preview["creating"] is True and "textPlan" not in preview
                    assert preview["receivePreview"]!=preview["project"]["preview"]
                    confirmation=dict(intent,contents=contents,preview=preview["project"]["preview"])
                    step=cur._prepare(cc.ENGINEERING+"create",confirmation)
                    slot,data=step.plan["id"],step.data
                    assert step.commission.previous is None and not (data.parent/"reference").exists()
                    desktop.pending=step
                    return
                if visits==2:
                    assert not cur.personal
                    goal=cur.info["focusGoal"]
                    assert host.changes.commissioned and not host.changes.local_text
                    assert host.changes.config["calls"]==0 and not hasattr(host,"auto_flow")
                    assert host.changes.mandate(goal)["body"]["text"]=="把「示例」改为「说明」"
                    desktop.pending=cur._prepare("return",dict(session=cur.session))
                    return
                assert cur.personal and not cur.info.get("unavailable")
                choice=dict(source,session=cur.session)
                assert post("projects",choice)==dict(items=[],blocked=0)
                status=post("engineering/projects",choice)
                assert not status["blocked"] and len(status["items"])==1
                item=status["items"][0]
                assert item["id"]==slot and item["assigned"] and item["remaining"]==1
                try: post("engineering/preview",dict(choice,id=slot))
                except (Refusal,ValueError): pass
                else: raise AssertionError("duplicate offer")
                links=project_follow_up.listing(cur)
                assert len(links["items"])==1 and links["items"][0]["topicId"]==source["topicId"]
                reconnect=cur._prepare("reopen",dict(id=slot,preview=cur.shelf.inspect(slot)["preview"],
                    link=links["items"][0]["link"]))
                assert reconnect.focus==goal
                snapshot=ledger(data)
                assert len(pc.mandates(data))==snapshot["development_orders"]==snapshot["requests"]==1
                assert not snapshot["development_pending"] and not snapshot["development_retries"]
                assert not list(data.rglob("order-1.json")) and not list(data.rglob("acceptance.json"))
                info.update(ledger=snapshot,remaining=item["remaining"],local_programs=0,
                    receipt_authorized=False,source_link_same_goal=True)
        with patch.object(project_server,"serve_workspace",handle),patch.object(browser_launch,"launch_browser",no_browser), \
             open(os.devnull,"w") as sink,redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        assert info and seal.intact(full=True)
        print(json.dumps(info,sort_keys=True),flush=True)

if __name__=="__main__": run()
