"""Small installed, in-process correctness check using only private, throwaway local fixtures.
Uses the release's desktop locks, permission checks, intake, journal, and ownership checks.
Substitutes a direct callback for HTTP serving. Does not launch any queues, browser, or operators.
"""
from pathlib import Path
from types import SimpleNamespace as NS
from base64 import b64encode
import itertools, os, runpy, sys, tempfile, secrets, json, sqlite3
from unittest.mock import patch
from contextlib import redirect_stderr

scratch=Path(os.environ.get("ZHAN_AUDIT_DIR",str(Path(__file__).resolve().parent))).resolve(strict=True)
if scratch.stat().st_mode & 0o077:
    raise SystemExit("Set ZHAN_AUDIT_DIR to your own existing private directory (mode 700).")
tempfile.tempdir = str(scratch)
os.environ.update(HOME=str(scratch), TMPDIR=str(scratch), XDG_DATA_HOME=str(scratch))
kit=Path(sys.argv[1]).resolve(strict=True)
for name in json.loads((kit/"manifest.json").read_bytes())["binaries"]:
    assert os.access(kit/name, os.X_OK), "Do not change the installation"
app=runpy.run_path(str(kit/"start.py"))
seal=app["boot"]()
assert seal.intact(full=True)
print(seal.identity(),flush=True)
from batch2_protocol import Refusal
from stage_e import engineering, project_server, project_commission as commission, workspace_switch as ws, project_continuation as pc
from stage_e.local_project import _publish
from stage_e import project_shelf, project_follow_up
from members.office import change_office, office
def local_temp(*args, **kwargs):
    if kwargs.get("dir")=="/tmp":
        kwargs["dir"]=scratch
    return tempfile.TemporaryDirectory(*args,**kwargs)
def reappoint(manager):
    first=manager.assigned_team()["engineering"]
    who=first["holder"]
    for action, extra in (("release", {}), ("appoint", dict(seatId="core.engineering"))):
        change_office(manager.registry, who, dict(action=action, requestId="audit-"+action,
                    version=office(manager.registry,who)["version"], **extra), authorize=manager.check)
    current=manager.assigned_team()["engineering"]
    assert current["holder"]==first["holder"] and current["term"]!=first["term"]

from verification.review_sources import checksum

def run(case):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        home=Path(tmp)
        profile=home/"personal"
        os.environ["GENAI_SPANS_DB"]=str(home/"test.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        raw=b"export const title = 'list';\n"
        people={r:engineering.create(home/r,r,"audit-"+r,r+"-fixture") for r in ("engineer","reviewer")}
        form=dict(title="测试甲",orders=3,**people,files=[dict(path="src/title.ts",size=len(raw),sha256=checksum(raw))])
        turns=itertools.count()
        result={"case":case}
        def handle(host,root,port,*,open_browser,link,desktop):
            nonlocal data,slot
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            turn=next(turns)
            assert turn<5
            desktop.check_owner()
            desktop.mark_started()
            prior=desktop.pending
            # In-memory transport only. Full installed host and authorization methods.
            server=NS(stage_e_project_host=host)
            current=ws._Workspace(desktop,server,host,prior)
            host.workbench.project_shelf=current
            current.authorize()
            if not current.personal:
                assert host.changes.commissioned and not host.changes.local_text and (desktop.collecting or turn==1 and case=="previous-term")
                current.info["relayWork"]=True
                marker=None
                if turn==1 and case=="init-journal":
                    journal=current.continuations.journal
                    issue=journal.issue
                    connect=sqlite3.connect
                    def fail_journal(path,*args,**kwargs):
                        if str(path).startswith(journal.file.as_uri()+"?mode=rw"):
                            raise sqlite3.OperationalError("simulated interruption at the first persistent journal connection")
                        return connect(path,*args,**kwargs)
                    def checked(*args,**kwargs):
                        with patch.object(sqlite3,"connect",fail_journal):
                            return issue(*args,**kwargs)
                    journal.issue=checked
                elif turn==1 and case=="init-confirm":
                    observed=[]
                    rel=current.continuations
                    snapshot=rel._snapshot
                    def checked():
                        observed.append(True)
                        if len(observed)==2:
                            raise OSError("injected final read error")
                        return snapshot()
                    rel._snapshot=checked
                elif (turn==1 and case=="init-term") or (turn==3 and case=="late-term"):
                    reappoint(host.changes)
                elif (turn==3 and case.startswith("late-")) or (turn==1 and case.startswith("init-")):
                    target,flag=case[5:].split("/",1)
                    marker=(data/"work" if target=="project" else profile/"desk")/flag
                    marker.touch()
                try:
                    commission.submit(current,prior)
                    if turn==3 or case.startswith("init-"):
                        result["submit"]="committed"
                except (OSError,ValueError,Refusal,sqlite3.Error) as exc:
                    if turn!=3 and not case.startswith("init-"): raise
                    result["submit"]="rejected/" + type(exc).__name__
                finally:
                    if marker: marker.unlink()
                if case=="previous-term" and turn==1:
                    reappoint(host.changes)
                    desktop.pending=current._prepare("return",dict(session=current.session))
                    return
                prior.back(failed=result.get("submit","").startswith("rejected"))
                return
            desktop.pending=None
            relay=current.continuations
            if turn==0:
                first=host.deliberations.record("",dict(text="请调整第一行",requestId="first"))
                intent=dict(session=current.session,topicId=first["id"],revision=first["revision"],form=form)
                offer=commission.prepare(current,commission.ENGINEERING+"prepare",intent)
                grant=dict(receive=True,preview=offer["receivePreview"])
                if case=="previous-term":
                    grant=dict(preview=offer["project"]["preview"])
                shift=current._prepare(commission.ENGINEERING+"create",dict(intent,
                       contents=[b64encode(raw).decode()],**grant))
                data,slot=shift.data,shift.plan["id"]
                desktop.pending=shift
                return
            if case=="init-journal" and turn==2:
                result["db_bytes"]=relay.journal.file.stat().st_size if relay.journal.exists() else None
                result["remaining"]=current.shelf.inspect(slot)["remaining"]
                result["mandates"]=len(pc.mandates(data))
                for name,action in (
                    ("entries",lambda:len(relay.journal.entries())),
                    ("from_note",lambda:len(project_follow_up.listing(current)["items"])),
                    ("reopen",lambda:current._prepare("reopen",dict(id=slot,preview=current.shelf.inspect(slot)["preview"])).data==data),
                    ("withdraw_other",lambda:relay.withdraw("a"*64) is None)):
                    try:
                        result[name]=action()
                    except (OSError,ValueError,Refusal,sqlite3.Error) as exc:
                        result[name]=str(exc)
                assert not list(data.rglob("acceptance.json"))
                return
            row=relay.journal.current(slot)
            if turn==2 and not case.startswith("init-"):
                assert (row is None and case=="previous-term") or (row.phase=="granted" and row.orders==1)
                assert len(pc.mandates(data))==1
                second=host.deliberations.record("",dict(text="请调整第二行",requestId="second"))
                intent=dict(session=current.session,topicId=second["id"],revision=second["revision"],id=slot)
                action=commission.ENGINEERING
                offer=commission.prepare(current,action+"preview",intent)
                if case=="previous-term":
                    result["receipt_offered"]="receivePreview" in offer
                    if not result["receipt_offered"]:
                        result.update(mandates=len(pc.mandates(data)),remaining=current.shelf.inspect(slot)["remaining"])
                        return
                body=dict(intent,receive=True,preview=offer["receivePreview"])
                marker=None
                if case=="stop":
                    relay.stop(dict(session=current.session,id=slot,revision=row.revision))
                    result["stopped"]=relay.journal.current(slot).phase
                    refreshed=commission.prepare(current,action+"preview",intent)
                    result["unchanged_preview"]=(refreshed["receivePreview"]==offer["receivePreview"])
                if case.startswith("early-"):
                    target,flag=case[6:].split("/",1)
                    marker=(data/"work" if target=="project" else profile/"desk")/flag
                    marker.touch()
                try:
                    desktop.pending=current._prepare(action+"open",body)
                    result["opening"]="allowed"
                    return
                except (OSError,ValueError,Refusal,sqlite3.Error) as exc:
                    result["opening"]="rejected/"+type(exc).__name__
                finally:
                    if marker: marker.unlink()
            row=relay.journal.current(slot)
            if case=="init-confirm":
                assert relay.journal.entries()==[]
                relay.start()
                assert relay.worker is None
                result["advertises_watch"]=current.info.get("watch",False)
                result["has_journal"]=relay.journal.exists()
                result["entries"]=len(relay.journal.entries())
                relay.close()
            result.update(phase=row.phase if row else None,journal_orders=row.orders if row else 0,mandates=len(pc.mandates(data)),
                          remaining=current.shelf.inspect(slot)["remaining"])
            assert not list(data.rglob("acceptance.json"))
        data=slot=None
        with patch.object(project_server,"serve_workspace",handle), patch.object(project_shelf,"TemporaryDirectory",local_temp), open(os.devnull,"w") as sink, redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        print(json.dumps(result,sort_keys=True),flush=True)

cases=sys.argv[2:] or ["stop","early-project/DEVELOPMENT_REVOKED","late-project/DEVELOPMENT_REVOKED"]
allowed=('early-project/DEVELOPMENT_REVOKED', 'init-confirm', 'init-journal', 'init-personal/DELIBERATIONS_REVOKED', 'init-project/DELIBERATIONS_REVOKED', 'init-term', 'late-personal/DELIBERATIONS_REVOKED', 'late-project/DELIBERATIONS_REVOKED', 'late-project/DEVELOPMENT_REVOKED', 'late-project/GOVERNANCE_REVOKED', 'late-term', 'previous-term', 'stop')
for case in cases:
    if case not in allowed: raise SystemExit("unknown case")
    run(case)
