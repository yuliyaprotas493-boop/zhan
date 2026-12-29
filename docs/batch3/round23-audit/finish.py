"""Read-only replay, and evidence export to this directory. No signing."""
from verify import *
for n,goal in goals.items():
    path,=(R/n/'work/private/trial-requests').glob('*.json')
    r=p.Review(path,C/('reviewer-'+n+'.json'))
    authorize(r)
    require(raw(path)==raw(C/n/'request.json') and r.gid==goal and not (r.folder/'acceptance.json').exists(),'identity or acceptance')
    print(n,goal,'authorized, seven seats, 36 files, no acceptance')
    r.unsigned=False
    plan,_,out=r.trial(1,'')
    assert plan['trial']==path.stem and len(r.calls)==1
    rows=[tuple(x) for x in r.money.execute('select status,charged,pending,conflict,dispatch_state from leases')]
    assert len(rows)==2 and sum(x[1] for x in rows)==r.calls[0]['tokens']
    assert all(x[0]==x[4]=='settled' and x[2:4]==(0,None) for x in rows)
    print(rows)
    assert read(r.folder/'meta.json')['status']=='completed'
    file,=(r.pr/'review-requests').glob('*.json')
    sig=raw(file.with_suffix('.sig'))
    r.verifier.verify(sig,raw(file))
    assert raw(file)==raw(C/('review-'+file.stem[:12]+'.json')) and sha(raw(file))==file.stem
    assert read(file)['trial']==path.stem
    for k,v in out.items():
        assert raw(r.folder/'files/work'/goal/k)==v==raw(T/n/k.removeprefix('candidate/'))
        print('Completed',k,sha(v))
    report=path.with_suffix('.evidence')
    assert raw(report)==raw(C/('trial-'+path.stem[:12]+'.json'))
    proof=read(report)
    for k,h in proof['images'].items():assert sha(raw(C/n/k))==h
    assert sha(raw(C/'baseline'/(n[:-2]+'.log')))==proof['negativeSHA256']
    for k,data in proof['rawLogs'].items():assert raw(C/n/k).decode()==data
    (C/n/'decision.json').write_bytes(raw(path.with_suffix('.decision')))
    (C/n/'review.hex').write_text(sig.hex()+'\n')
