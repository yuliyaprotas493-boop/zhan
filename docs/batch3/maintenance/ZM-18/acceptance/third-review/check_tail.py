"""Observe the last source check after the ordinary final settings read. Never bypass a check."""
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import sys,json

assert len(sys.argv)==3
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_orders import cc,di,Refusal,check_once
from stage_e import personal_intake
from members.office import change_office,office

def exercise(case):
    submit=cc.submit
    register=di._register
    settings=personal_intake.settings
    effects={}
    trace=[]
    def during_submit(current,prior):
        profile=current.desktop.profile
        service=current.host.workbench.text_service
        conn=current.host.workbench.personal_intake
        book=conn.book
        manager=current.host.changes
        assert manager.config["calls"]==0
        marker=profile/"desk/DELIBERATIONS_REVOKED"
        read_seats=conn._seats
        originals=service.originals
        tx=ref=None
        first=None
        def stage(manager,db,*a,**kw):
            nonlocal tx,ref
            ref=register(manager,db,*a,**kw)
            assert db.in_transaction
            for name in ("development_pending","requests","development_orders"):
                assert db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0]==1
            tx=db
            trace.append("staged")
            return ref
        def reference():
            result=originals()
            if tx is not None and len(trace)<6:
                assert tx.in_transaction
                trace.append("reference-read")
            return result
        def seats():
            nonlocal first
            if tx is None or len(trace)>=6: return read_seats()
            assert tx.in_transaction
            try: result=read_seats()
            except Refusal:
                trace.append("source-denied")
                raise
            if first is None:
                first=result["engineering"]
                trace.append("initial-term")
            else:
                current_seat=result["engineering"]
                assert first["holder"]==current_seat["holder"]
                trace.append("same-term" if first["term"]==current_seat["term"] else "new-term")
            return result
        def during_settings(*a,**kw):
            if tx is not None and "settings-start" not in trace:
                assert tx.in_transaction and trace[-1]=="initial-term" and book.authorize() is True
                trace.append("settings-start")
                if case=="discussion":
                    marker.touch(exist_ok=False)
                    try: book.authorize()
                    except Refusal: pass
                    else: raise AssertionError("source was not revoked")
                elif case=="term":
                    who=first["holder"]
                    for action,plus in (("release",{}),("appoint",dict(seatId="core.engineering"))):
                        change_office(manager.registry,who,dict(action=action,requestId="tail-"+action,
                            version=office(manager.registry,who)["version"],**plus),authorize=manager.check)
                    now=manager.assigned_team()["engineering"]
                    assert first["term"]!=now["term"] and who==now["holder"]
                else:
                    assert case=="control"
                result=settings(*a,**kw)
                trace.append("settings-read")
                return result
            return settings(*a,**kw)
        with patch.object(di,"_register",stage),patch.object(service,"originals",reference), \
             patch.object(conn,"_seats",seats),patch.object(personal_intake,"settings",during_settings):
            try:
                result=submit(current,prior)
                effects["submit"]="completed"
                return result
            except (OSError,ValueError,Refusal) as err:
                effects["submit"]=type(err).__name__
                raise
            finally:
                if case=="discussion" and marker.exists(): marker.unlink()
                assert ref is not None
                root=prior.data/"work"
                effects["record"]=int((root/"records"/ref).is_file())
                effects["pointers"]=len(list((root/"goals").glob("g-*/mandate.json")))
                effects["folders"]=len(list((root/"goals").glob("g-*")))
    out=StringIO()
    with redirect_stdout(out),patch.object(cc,"submit",during_submit):
        check_once("control")
    report=json.loads(out.getvalue())
    report.update(effects,case="tail-"+case,trace=trace)
    print(json.dumps(report,sort_keys=True),flush=True)
    assert trace==["staged","reference-read","initial-term","settings-start","settings-read",
                   {"discussion":"source-denied","term":"new-term","control":"same-term"}[case]]
    debit=int(case=="control")
    assert report["ledger"]==dict(development_orders=debit,requests=debit,development_pending=0,development_retries=0)
    assert report["folders"]==report["record"]==report["pointers"]==debit
    assert report["remaining"]==2-debit and report["unavailable"] is (not debit)

for name in ("discussion","term","control"):
    exercise(name)
