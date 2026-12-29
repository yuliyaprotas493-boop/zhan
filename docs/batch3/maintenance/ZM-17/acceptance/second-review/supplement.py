"""In-process installed-desktop checks. No HTTP, automatic queue, signing or acceptance."""
import os,sys,tempfile,sqlite3,runpy,json,itertools,secrets
from pathlib import Path
from base64 import b64encode
from contextlib import contextmanager,redirect_stderr,closing
from unittest.mock import patch
from types import SimpleNamespace as NS

if not sys.flags.isolated or not __debug__:
    raise SystemExit("Run with python3 -IB and assertions enabled.")
base=Path(os.environ["ZHAN_AUDIT_DIR"]).resolve(strict=True)
assert base.is_dir() and not base.stat().st_mode & 0o077
tempfile.tempdir=str(base)
os.environ.update(HOME=str(base),TMPDIR=str(base),XDG_DATA_HOME=str(base))
kit=Path(sys.argv[1]).resolve(strict=True)
for p in json.loads((kit/"manifest.json").read_bytes())["binaries"]:
    assert os.access(kit/p,os.X_OK)
app=runpy.run_path(str(kit/"start.py"))
seal=app["boot"]()
assert seal.intact(full=True)
print(json.dumps(seal.identity(),sort_keys=True),flush=True)
from stage_e import engineering, project_server, workspace_switch as ws, project_commission as cc
from stage_e import project_shelf, project_follow_up, development_intake as di
from stage_e import project_continuation as pc, continued_projects as cp, browser_launch
from stage_e.local_project import _publish
from batch2_protocol import Refusal
from verification.review_sources import checksum

CASES=("no-receipt","first-opt-in","stop-and-renew","pre-publish","in-order-project",
       "in-order-personal","no-grant-changed")
cases=tuple(sys.argv[2:]) or CASES
assert set(cases)<=set(CASES)
def local_temp(*args,**kwargs):
    if kwargs.get("dir")=="/tmp": kwargs["dir"]=base
    return tempfile.TemporaryDirectory(*args,**kwargs)

@contextmanager
def no_browser(server,host,enabled,*,link=False,handoff=None):
    if handoff: handoff("local-test-callback")
    yield

def denied(f):
    try: f()
    except (ValueError,Refusal): return True
    raise AssertionError("stale or mismatched selection was accepted")

def ledger(data):
    path=data/"work/goals/.requests.sqlite3"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as con:
        return {t:con.execute("SELECT count(*) FROM "+t).fetchone()[0]
                for t in ("requests","development_orders","development_pending","development_retries")}

def run(case):
    with tempfile.TemporaryDirectory(dir=base) as temp:
        home=Path(temp)
        profile=home/"personal"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        raw=b"export const title='test';\n"
        people={r:engineering.create(home/r,r,"audit-"+r,"fixture-"+r) for r in ("engineer","reviewer")}
        form=dict(title="核对临时工程",orders=3,**people,
                  files=[dict(path="list.ts",size=len(raw),sha256=checksum(raw))])
        turns=itertools.count()
        result=dict(case=case)
        data=slot=None
        old_row=None
        state=dict()
        original_submit=cc.submit
        original_start=cp.Supervisor.start

        def safe_start(service):
            # Skip real worker launches at a desk with a live grant. Use the real
            # start logic when no grant exists, an empty journal exists or all are stopped.
            if any(r.phase=="granted" for r in service.journal.entries()): return
            original_start(service)
            assert service.worker is None

        def submit(current,prior):
            if case=="pre-publish":
                target=current.continuations.journal.file
                def fail(path,raw):
                    assert path==target and len(raw)>0 and not path.exists()
                    result["schema_ready_before_failure"]=True
                    raise OSError("test before publishing the grant journal")
                with patch.object(pc,"_new_file",fail):
                    return original_submit(current,prior)
            if case in ("in-order-project","in-order-personal"):
                gate=(data/"work" if case.endswith("-project") else profile/"desk")/"DELIBERATIONS_REVOKED"
                register=di._register
                def at_write(manager,db,*a,**kw):
                    ret=register(manager,db,*a,**kw)
                    assert db.in_transaction
                    result["staged_before_revocation"]=db.execute(
                        "SELECT count(*) FROM development_pending").fetchone()[0]
                    assert result["staged_before_revocation"]==1
                    gate.touch(exist_ok=False)
                    return ret
                try:
                    with patch.object(di,"_register",at_write):
                        return original_submit(current,prior)
                finally:
                    if gate.exists(): gate.unlink()
            if case=="no-grant-changed" and state["turn"]==3:
                # Synthetic interleaving only. The genuine legacy permission is
                # issued for the first test order and stopped before the new intake.
                service=current.continuations
                assert not service.journal.exists()
                assert prior.commission.replacing==pc.grant_stamp(None)
                offer=service.offer()["offer"]
                assert offer["orders"]==1 and offer["relay"] is True
                service.handoff(dict(session=current.session,preview=offer["preview"],relay=True))
                service.withdraw(slot)
                assert service.journal.current(slot).phase=="stopped"
                result["intervening_grant_stopped"]=True
            return original_submit(current,prior)

        def handle(host,root,port,*,open_browser,link,desktop):
            nonlocal data,slot,old_row
            turn=state["turn"]=next(turns)
            assert 0<=turn<=4
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            desktop.mark_started()
            server=NS(stage_e_project_host=host,server_port=20000+turn,
                      stage_e_hub=NS(publish=lambda event:None))
            was_collecting=desktop.collecting
            with desktop.active(server,host,False,False) as serve:
                current=server.desktop_turn
                service=current.continuations
                journal=service.journal
                if was_collecting:
                    assert serve is False
                    return
                if not current.personal:
                    assert turn in (1,3)
                    if case=="pre-publish":
                        assert turn==3 and "focusGoal" not in current.info
                        gid,=pc.mandates(data)
                        host._check_goal(gid)
                        assert host.changes.mandate(gid)["body"]["text"]=="核对首单"
                        result["opened_original"]=True
                    else:
                        assert current.info["focusGoal"] in pc.mandates(data)
                    assert not journal.exists()
                    desktop.pending=current._prepare("return",dict(session=current.session))
                    return
                action=cc.ENGINEERING
                if turn==0:
                    assert not journal.exists() and "watch" not in current.info
                    note=host.deliberations.record("",dict(text="核对首单",requestId="first"))
                    proposal=dict(session=current.session,topicId=note["id"],revision=note["revision"],form=form)
                    offer=cc.prepare(current,action+"prepare",proposal)
                    only=offer["project"]["preview"]
                    receive=offer["receivePreview"]
                    assert only!=receive and not journal.exists()
                    complete=dict(proposal,contents=[b64encode(raw).decode()])
                    denied(lambda:current._prepare(action+"create",dict(complete,preview=only,receive=True)))
                    denied(lambda:current._prepare(action+"create",dict(complete,preview=receive)))
                    assert not journal.exists() and current.shelf.list()==dict(items=[],blocked=0)
                    result["mixed_credentials_refused"]=True
                    use=case in ("stop-and-renew","pre-publish","in-order-project","in-order-personal")
                    grant=dict(preview=receive,receive=True) if use else dict(preview=only)
                    step=current._prepare(action+"create",dict(complete,**grant))
                    data,slot=step.data,step.plan["id"]
                    assert not journal.exists() and not (data/"work").exists()
                    assert step.commission.expected==(pc.grant_stamp(None) if use else None)
                    desktop.pending=step
                    return
                assert not list(data.rglob("acceptance.json"))
                assert (data/"samples/list.ts").read_bytes()==raw
                rows=ledger(data)
                n=rows["development_orders"]
                assert n==len(pc.mandates(data))==rows["requests"]
                assert rows["development_pending"]==0
                assert current.shelf.inspect(slot)["remaining"]==3-n
                row=journal.current(slot)
                if turn==2 and case in ("in-order-project","in-order-personal"):
                    assert current.info.get("unavailable") and not any(rows.values())
                    assert row is None and not journal.exists() and "watch" not in current.info
                    assert project_follow_up.listing(current)==dict(items=[],blocked=0)
                elif turn==2 and case=="pre-publish":
                    assert current.info.get("unavailable") and n==1 and not journal.exists()
                    assert "watch" not in current.info and len(project_follow_up.listing(current)["items"])==1
                    desktop.pending=current._prepare("reopen",dict(id=slot,preview=current.shelf.inspect(slot)["preview"]))
                    return
                elif turn==2:
                    assert n==1 and not current.info.get("unavailable")
                    if case=="stop-and-renew":
                        assert row and row.phase=="granted" and row.orders==1
                        old_row=row
                    else:
                        assert row is None and not journal.exists() and "watch" not in current.info
                    text="核对首单" if case=="stop-and-renew" else "核对第二单"
                    note=host.deliberations.record("",dict(text=text,requestId="again"))
                    intent=dict(session=current.session,topicId=note["id"],revision=note["revision"],id=slot)
                    offer=cc.prepare(current,action+"preview",intent)
                    if case=="stop-and-renew":
                        service.stop(dict(session=current.session,id=slot,revision=row.revision))
                        stale=dict(intent,receive=True,preview=offer["receivePreview"])
                        denied(lambda:current._prepare(action+"open",stale))
                        refreshed=cc.prepare(current,action+"preview",intent)
                        assert offer["receivePreview"]!=refreshed["receivePreview"]
                        assert offer["project"]["preview"]==refreshed["project"]["preview"]
                        assert journal.current(slot).phase=="stopped" and ledger(data)==rows
                        result["stale_refused_before_new_consent"]=True
                        offer=refreshed
                    else:
                        assert not journal.exists()
                    grant=(dict(preview=offer["project"]["preview"]) if case=="no-receipt"
                           else dict(preview=offer["receivePreview"],receive=True))
                    desktop.pending=current._prepare(action+"open",dict(intent,**grant))
                    return
                elif turn==4:
                    if case=="no-grant-changed":
                        assert current.info.get("unavailable") and n==1 and row.phase=="stopped"
                        assert result["intervening_grant_stopped"] and row.orders==1
                    elif case=="pre-publish":
                        assert n==1 and result["opened_original"] and not current.info.get("unavailable")
                        assert not journal.exists() and "watch" not in current.info
                    elif case=="no-receipt":
                        assert n==2 and not journal.exists() and "watch" not in current.info
                    else:
                        assert row.phase=="granted" and row.orders==n and not current.info.get("unavailable")
                        if case=="stop-and-renew":
                            assert n==1 and row.revision!=old_row.revision and rows["development_retries"]==1
                        else:
                            assert n==2 and rows["development_retries"]==0
                    links=project_follow_up.listing(current)
                    assert links["blocked"]==0
                    assert len(links["items"])==(1 if case in ("pre-publish","no-grant-changed") else 2)
                    result["idea_links"]=len(links["items"])
                else: raise AssertionError("unexpected desk")
                result.update(ledger=rows,remaining=3-n,journal_exists=journal.exists(),
                              phase=row.phase if row else None,authorized_orders=row.orders if row else 0)
                if row is None: result["watch"]=current.info.get("watch",False)
                state["done"]=True

        with patch.object(project_server,"serve_workspace",handle),patch.object(browser_launch,"launch_browser",no_browser), \
             patch.object(project_shelf,"TemporaryDirectory",local_temp),patch.object(cp.Supervisor,"start",safe_start), \
             patch.object(cc,"submit",submit),open(os.devnull,"w") as sink,redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        assert state.get("done") and seal.intact(full=True)
        print(json.dumps(result,sort_keys=True),flush=True)
for case in cases:
    run(case)
