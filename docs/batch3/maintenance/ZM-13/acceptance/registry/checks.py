"""Read only selected definitions from candidate and run isolated lifecycle tests.
No product, journal, order, signature, key, or process is created.
"""
import ast, contextlib, fcntl, json, os, queue, re, sqlite3, stat, subprocess, threading, time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from typing import NamedTuple
from functools import wraps
from dataclasses import dataclass
from unittest.mock import patch

COMMIT="82e6d5f0"
def load_source(filename, names):
    filepath="backend/"+filename+".py"
    contents=subprocess.check_output(["git","-C","/opt/zhan-history/site-11","show",COMMIT+":"+filepath],text=True)
    nodes=[]
    for node in ast.parse(contents, filename=filepath).body:
        if isinstance(node,ast.Assign):
            if any(isinstance(t,ast.Name) and t.id in names.split() for t in node.targets):
                nodes.append(node)
        elif getattr(node,"name",None) in names.split():
            nodes.append(node)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),filepath,"exec"),globals())
class Refusal(ValueError):
    pass
load_source("verification/review_sources","HEX Mismatch require checksum encode digest unique parse directory read")
load_source("stage_e/decision_costs","ReadOverlap stable_read")
load_source("stage_e/orchestrator","read_json")
load_source("stage_e/project_shelf","_INVALID _regular readable_work Shelf")
load_source("stage_e/project_continuation","_PROTOCOL observe_order Batch preview inbox_stamp")
load_source("stage_e/auto_flow","AutoFlow")
load_source("stage_e/development_queue","Queue _Wait _stamp _request_stamp _notice_stamp _NOTICES _changed")
load_source("stage_e/continued_worker","Window")
load_source("stage_e/continued_projects","Waiting Supervisor")
load_source("stage_e/request_identity","acquire_command command")
wb_command=command
load_source("stage_e/work_site","command")
site_command=command
EVIDENCE_LIMIT=32*1024*1024
work_order=NS(LIMIT=16*1024*1024)
with TemporaryDirectory(dir=Path.cwd()) as tmp:
    profile=Path(tmp)/'sim'
    profile.mkdir(mode=0o700)
    (profile/'desk').mkdir(mode=0o700)
    shelf=Shelf(profile,'0'*32,lambda:True)
    gid='g-a1b2c3d4e5'
    item=NS(id='sample',revision='sample-revision')
    root=shelf.root/item.id/'project'
    root.mkdir(mode=0o700,parents=True)
    work=root/'work'
    work.mkdir(mode=0o700)
    (work/'.owner').touch()
    private=work/'private'
    private.mkdir(mode=0o700)
    inbox=private/'trial-requests'
    inbox.mkdir(mode=0o700)
    (inbox/'sample.json').touch()
    goal=work/'goals'/gid
    goal.mkdir(parents=True)
    batch=Batch(root,{}, {gid:'demo'},'constant',relay=True)
    host=NS(workbench=NS(gdir=lambda g:batch.root/g),root=private)
    manager=host.changes=NS(wb=host.workbench,host=host)
    q=manager.queue=Queue(manager)
    host.auto_flow=AutoFlow(host,lambda _:None)
    clock=[0]
    step=[2]
    def monotonic():
        return clock[0]
    def parent(wait=0):
        if wait:
            clock[0]+=step[0]
        return True
    def mandates(data):
        assert data==batch.data
        return batch.orders
    win=Window(None,NS(returned=0),batch,parent)
    win.host=host
    win.ready=lambda:True
    win.authorize=lambda:True
    req=inbox/'sample.json'
    resp=inbox/'sample.decision'
    ev=inbox/'sample.evidence'
    for issue in [None,'missing','mismatch','invalid','receiving']:
        for path in [resp,ev]:
            if path.exists():
                path.unlink()
        if issue:
            resp.touch()
            if issue in ('mismatch','invalid'):
                ev.touch()
        q.waiting[gid]=_Wait(resp,_request_stamp(resp),_request_stamp(req),_request_stamp(ev),issue)
        assert not _changed(q.waiting[gid])
        clock[0]=0
        status=win.follow(None)
        print(f'wait.issue={str(issue):>10}; follow={status}; simulation elapsed={clock[0]}s')
        assert (status,clock[0])==(('attention',902) if issue else ('waiting',0))
    assert not (goal/'verification-report.json').exists()
    # Common writer lock while a private progress read tries to acquire the shared lock.
    # A shelf entry is a stub. Use the actual locking, validation, and scan behavior.
    shelf._access=lambda:nullcontext('sample')
    shelf._check=lambda:None
    shelf._inspect=lambda owner,key,select=None:{'title':key}
    def visit(view):
        with site_command(root,gid):
            return [view]
    with wb_command(host.workbench,gid):
        before=shelf.scan(visit)
    after=shelf.scan(visit)
    print(f'personal progress scan during exclusive command={before}; after release={after}')
    assert before=={'items':[],'blocked':1} and after['blocked']==0
    # Signature wait at the delivery stage, independent of any role or credential.
    meta=goal/'meta.json'
    meta.write_text('{"status":"awaiting_review","paused":false}')
    host.auto_flow.seen[gid]=(meta.stat().st_mtime_ns,None)
    clock[0]=0
    assert win.follow(None)=='waiting' and clock[0]==0
    print('final signature wait relinquishes worker')
    meta.unlink()
    # Manual pause of a single item and mixed batch, using synthetic empty directories.
    mark=goal/'development-paused'
    mark.touch()
    assert preview(batch,'session') is None
    mark.unlink()
    g2='g-a1b2c3d4e6'
    (batch.root/g2).mkdir()
    mixed=Batch(root,{}, {gid:'demo',g2:'demo2'},'constant',relay=True)
    a=preview(mixed,'session')
    mark.touch()
    b=preview(mixed,'session')
    print('mixed paused batch preview',a['unfinished'],'->',b['unfinished'],'unchanged token',a['preview']==b['preview'])
    assert b['unfinished']==1 and a['preview']==b['preview']
    mark.unlink()
    # Check two orders in the same batch. A reviewer hold is a notice, not a decision.
    # Do not construct or validate any role statement or signature.
    resp.unlink(missing_ok=True)
    ev.unlink(missing_ok=True)
    other_request=inbox/'other.json'
    other_response=inbox/'other.decision'
    hold=inbox/'sample.context'
    hold.touch()
    other_request.touch()
    q.waiting[gid]=_Wait(resp,None,_request_stamp(req),None,None,_notice_stamp(resp))
    q.waiting[g2]=_Wait(other_response,None,_request_stamp(other_request),None,None)
    assert not _changed(q.waiting[gid]) and not _changed(q.waiting[g2])
    pair=Window(None,NS(returned=0),mixed,parent)
    pair.host=host
    pair.ready=lambda:True
    pair.authorize=lambda:True
    batch=mixed
    clock[0]=0
    result=pair.follow(None)
    assert result=='waiting'
    before=pair.inbox
    other_response.touch()
    assert inbox_stamp(root)!=before and not pair._yieldable([gid,g2])
    calls=[]
    q._process=lambda key,review_only:calls.append((key,review_only))
    q.scan()
    assert calls==[(g2,True)] and gid in q.waiting
    print('same-project hold + idle →',result,'; changed sibling selected by original Queue.scan',calls)
    other_response.unlink()
    hold.unlink()
    resp.touch()
    q.waiting[gid]=_Wait(resp,_request_stamp(resp),_request_stamp(req),None,'missing')
    q.waiting[g2]=_Wait(other_response,None,_request_stamp(other_request),None,None)
    step[0]=2
    clock[0]=0
    result=pair.follow(None)
    assert result=='attention' and clock[0]==902
    print('same-project missing + idle →',result,'at',clock[0],'; still pending',mixed.progress())
    # Active writer on one of two goals causes shelf to lose both rows.
    def visit_pair(view):
        rows=[]
        for key in [gid,g2]:
            with site_command(root,key):
                rows.append(dict(view,goal=key))
        return rows
    (batch.root/g2/'.command.lock').touch()
    with wb_command(host.workbench,g2):
        before_pair=shelf.scan(visit_pair)
    after_pair=shelf.scan(visit_pair)
    assert before_pair==dict(items=[],blocked=1) and len(after_pair['items'])==2
    print('same-project progress read, sibling busy →',before_pair,'; after release',len(after_pair['items']))
    # Monitor only the real scheduler's wake conditions, using an inert journal pointer.
    def simulate_change(label,change):
        stamp=inbox_stamp(root)
        s=Supervisor.__new__(Supervisor)
        s.lock=threading.Condition()
        s.journal=NS(profile=profile,live=lambda _:True)
        s.parked={item.revision:(item,stamp)}
        s.closing=False
        ticks=[0]
        def tick(timeout):
            ticks[0]+=1
            if ticks[0]==1:
                change()
            if ticks[0]==10:
                s.closing=True
        s.lock.wait=tick
        jobs=list(s._scheduled([]))
        print(f'parked change={label} scheduled after {ticks[0]} checks: {len(jobs)}')
        return len(jobs)
    desk_mark=profile/'desk'/'DELIBERATIONS_REVOKED'
    assert simulate_change('desk revoke',desk_mark.touch)==0
    desk_mark.unlink()
    assert simulate_change('incoming file',lambda:(inbox/'changed.context').touch())==1
    assert simulate_change('project revoke',lambda:(work/'DEVELOPMENT_REVOKED').touch())==1
