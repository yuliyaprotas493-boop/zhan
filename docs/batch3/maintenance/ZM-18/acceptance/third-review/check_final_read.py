"""Withdraw a grant while the candidate rechecks reference originals inside the intake transaction."""
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import sys,json

cases=sys.argv[3:]
del sys.argv[3:]
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_orders import cc,di,tp,Refusal,check_once
from members.office import change_office,office

def exercise(case):
    submit=cc.submit
    register=di._register
    extra={}
    def during_submit(current,prior):
        profile=current.desktop.profile
        service=current.host.workbench.text_service
        retrieve=service.originals
        book=current.host.workbench.personal_intake.book
        mark=profile/"desk/DELIBERATIONS_REVOKED" if case=="discussion" else tp.location(profile)/"reviewer/STOP"
        staged=None
        def stage(manager,db,*a,**kw):
            nonlocal staged
            ref=register(manager,db,*a,**kw)
            assert db.in_transaction
            assert db.execute("SELECT COUNT(*) FROM development_pending").fetchone()[0]==1
            staged=db
            extra["staged"]=1
            return ref
        def read_reference():
            if staged is not None and "triggered" not in extra:
                assert staged.in_transaction
                assert book.authorize() is True
                assert service.available(current.host.changes)
                if case=="term":
                    manager=current.host.changes
                    first=manager.assigned_team()["engineering"]
                    who=first["holder"]
                    for action,plus in (("release",{}),("appoint",dict(seatId="core.engineering"))):
                        change_office(manager.registry,who,dict(action=action,requestId="late-"+action,
                            version=office(manager.registry,who)["version"],**plus),authorize=manager.check)
                    seat=manager.assigned_team()["engineering"]
                    assert first["term"]!=seat["term"] and first["holder"]==seat["holder"]
                else:
                    mark.touch(exist_ok=False)
                    if case=="discussion":
                        try: book.authorize()
                        except Refusal: pass
                        else: raise AssertionError("expected withdrawn discussion grant")
                    else:
                        assert not service.available(current.host.changes)
                extra["triggered"]=True
            return retrieve()
        with patch.object(di,"_register",stage),patch.object(service,"originals",read_reference):
            try:
                result=submit(current,prior)
                extra["submit"]="completed"
                return result
            except (OSError,ValueError,Refusal) as err:
                extra["submit"]=type(err).__name__
                raise
            finally:
                if case!="term" and mark.exists(): mark.unlink()
    out=StringIO()
    with redirect_stdout(out),patch.object(cc,"submit",during_submit):
        check_once("control")
    report=json.loads(out.getvalue())
    assert extra["triggered"] and report["case"]=="control"
    report.update(extra,case="during-final-read-"+case)
    print(json.dumps(report,sort_keys=True),flush=True)

assert cases and set(cases)<={"discussion","reviewer","term"}
for name in cases: exercise(name)
