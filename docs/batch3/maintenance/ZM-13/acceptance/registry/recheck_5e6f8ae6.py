"""Independent scheduler and lock regression, selecting only committed source.
No installation, keys, dispatch, authorization or operator interchange.
Run inside the same scratch directory with python -IB recheck_5e6f8ae6.py.
"""
import logging, hashlib
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
here=Path(__file__).parent.resolve()
assert Path.cwd()==here
original=(here/'checks.py').read_text()
prefix=original[:original.index('    # Common writer lock')]
prefix=prefix.replace('COMMIT="82e6d5f0"','COMMIT="5e6f8ae6"')
prefix=prefix.replace("==(('attention',902) if issue else ('waiting',0))","==('waiting',0)")
prefix=prefix.replace('    print(f\'wait.issue=', '    print(f\'wait.issue=')
original_pair=original[original.index('    # Signature wait'):original.index('    # Active writer')]
original_pair=original_pair.replace("result=='attention' and clock[0]==902", "result=='waiting' and clock[0]==0")
repeat=prefix+original_pair+'''
    # One sibling changes while the first is waiting for evidence.
    stamp=pair.inbox
    other_response.touch()
    assert stamp!=inbox_stamp(root) and not pair._yieldable([gid,g2])
    calls.clear()
    q.scan()
    assert calls==[(g2,True)] and gid in q.waiting
    print('missing evidence on A, incoming B: queued for recheck', calls)
    q.waiting.pop(g2,None)
    old=inbox_stamp(root)
    stage=work/'pending-test'
    stage.touch()
    stage.rename(ev)
    assert inbox_stamp(root)!=old and not pair._yieldable([gid])
    calls.clear()
    q.scan()
    assert calls==[(gid,True)]
    assert not (goal/'verification-report.json').exists()
    print('evidence publication on A: queued for recheck', calls, 'no delivery')
    # Verify the real project_follow_up listing, stock per-goal locks and Shelf.scan.
    # Only identity, registry, immutable order and progress data are synthetic stubs.
    load_source('stage_e/project_continuation','_GOAL')
    load_source('stage_e/project_follow_up','_links listing')
    load_source('stage_e/request_identity','request_digest')
    shelf._access=lambda:nullcontext('sample')
    shelf._check=lambda:None
    shelf._inspect=lambda owner,key,select=None:dict(title=key,id=key,preview='demo',remaining=0,orders=2,engineer={},reviewer={})
    for g,ref in mixed.orders.items():
        (batch.root/g/'mandate.json').write_text(json.dumps(ref))
        (batch.root/g/'.command.lock').touch()
    records={g:dict(team={},body={'text':'test-'+g}) for g in mixed.orders}
    topics={g:(1,m['body']['text'],'head') for g,m in records.items()}
    visible=lambda book:nullcontext(topics)
    _reader=lambda p:nullcontext(NS(execute=lambda q:mixed.orders.items()))
    _destination=lambda w:('ref',dict(org_id='mock'),'dest')
    text_scope=NS(local=lambda *a:False)
    personal_intake=NS(request_key=lambda binding,topic,destination:topic)
    development_intake=NS(lookup=lambda db,key:(request_digest(dict(records[key]['body'],requestId=key)),key),
        effective_text=lambda local,m:m['body']['text'])
    _continuing=lambda *args:'queued'
    _outcome=lambda *args:'pending'
    noop=lambda *args:None
    work_site=NS(checked_mandate=lambda w,ref,g,mref:records[g],check_registration=noop,
        check_terms=noop,command=site_command,Site=lambda d,g:NS(mref=mixed.orders[g],ref='ref',
        mandate=records[g],pending_progress=lambda:dict(step='author',round=1),current=noop))
    cur=NS(shelf=shelf,host=NS(deliberations=NS(binding='test')),desktop=NS(owner=None),
        continuations=NS(journal=NS(entries=lambda:[]),lock=threading.Condition(),active=None,seal=None))
    base=listing(cur,progress=True)
    assert base['blocked']==0 and len(base['items'])==2
    with wb_command(host.workbench,g2):
        one=listing(cur,progress=True)
        with wb_command(host.workbench,gid):
            both=listing(cur,progress=True)
    again=listing(cur,progress=True)
    assert one==dict(items=[a for a in base['items'] if a['topicId']==gid],blocked=1)
    assert both==dict(items=[],blocked=1) and again==base
    print('real listing with 0/1/2/0 locked items, (visible,blocked)',
        [(len(x['items']),x['blocked']) for x in [base,one,both,again]])
    # New desktop retention exercised via original start(), _run(), _scheduled() and close().
    # The process boundary is a counter. The journal exists only in RAM.
    load_source("stage_e/workspace_switch","Desktop")
    load_source("stage_e/project_continuation","check_profile")
    personal_space=NS(_sealed=lambda profile:dict(organization='test'),_SCHEMA='test')
    owner=digest(personal_space._sealed(profile))
    desk=profile/'desk'
    original_read=read
    def read(path,*args):
        if path==desk/'authority.json':
            return encode(dict(deliberations=dict(org_id='test',
                project_id='p-'+digest(['test',personal_space._sealed(profile)])[:24])))
        return original_read(path,*args)
    assert check_profile(profile,owner) is True
    @dataclass(frozen=True)
    class SimRow:
        id:str='sample'
        revision:str='simrev'
        phase:str='granted'
        package:str='test-package'
        orders:int=2
        returned:int=0
    row=SimRow()
    journal=NS(profile=profile,owner=owner,exists=lambda:True,entries=lambda:[row],
        live=lambda it:it.revision==row.revision and row.phase=='granted', current=lambda key:row)
    def update(it,phase,n):
        global row
        row=replace(row,phase=phase,returned=n)
    journal.update=update
    Journal=lambda *a:journal
    text_programs=NS(_seal=noop)
    calls=[]
    class TestSupervisor(Supervisor):
        def _launch(self,it):
            global row
            calls.append(it.id)
            stamp=inbox_stamp(root)
            row=replace(row,returned=1)
            return Waiting(stamp)
    def setup(desktop,selected=None):
        cur=NS(personal=not selected,desktop=desktop,info={},
            host=NS(workbench=NS(trial=NS(digest='test-package'))))
        return TestSupervisor(cur,NS(plan=dict(id=selected)))
    def switch(desktop,selected=None):
        s=setup(desktop,selected)
        s.start()
        if s.worker:
            with s.lock:
                assert s.lock.wait_for(lambda:bool(s.parked),timeout=2)
                assert s.parked[row.revision][0]==row
        s.close()
        assert not s.worker or not s.worker.is_alive()
        return len(calls)
    desktop=Desktop(profile)
    n=[switch(desktop,selected) for selected in [None,'project-b',None,'sample']]
    print('unchanged workspace switch launch totals',n,'self-open drops parked',not desktop.parked)
    assert n==[1,1,1,1] and not desktop.parked
    desktop=Desktop(profile)
    assert switch(desktop)==2
    print('separate Desktop restart rechecks once')
    # Trigger deterministic polls, no sleeping. Real profile checks use only inert scratch state.
    def poll(change):
        s=setup(desktop)
        ticks=[0]
        def sample(timeout):
            ticks[0]+=1
            if ticks[0]==1:
                change()
            if ticks[0]==4:
                s.closing=True
        s.lock.wait=sample
        s._run([])
        return len(calls),row.phase,len(desktop.parked)
    assert poll(noop)==(2,'granted',1)
    incoming=poll(lambda:(inbox/'changed.context').touch())
    print('incoming after switch (launches,phase,parked)',incoming)
    assert incoming==(3,'granted',1)
    assert poll(noop)==incoming
    # An ordinary project revoke fails readable_work at the stub worker boundary.
    with patch.object(logging,'warning'):
        revoked=poll(lambda:(work/'DEVELOPMENT_REVOKED').touch())
    print('project revoke (launches,phase,parked)',revoked)
    assert revoked==(4,'attention',0)
    (work/'DEVELOPMENT_REVOKED').unlink()
    assert switch(desktop)==4
    for name in ['REVOKED','DELIBERATIONS_REVOKED']:
        row=SimRow()
        n=switch(desktop)
        with patch.object(logging,'warning'):
            revoked=poll(lambda:(desk/name).touch())
        print('desk revoke',name,'(additional launches,phase,parked)',(revoked[0]-n,*revoked[1:]))
        assert revoked==(n,'attention',0)
        (desk/name).unlink()
        assert switch(desktop)==n and not desktop.parked
    print('PASS scheduler, evidence wait, sibling progress, profile withdrawal, workspace switch')
'''
exec(compile(repeat,'recheck_5e6f8ae6.dynamic','exec'),globals())
