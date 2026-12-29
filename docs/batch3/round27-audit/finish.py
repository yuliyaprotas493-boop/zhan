"""Read-only replay, and evidence export to this directory. No signing."""
from verify import *
for n in sys.argv[1:] or ['grow39']:
    goal=goals[n]
    path,=(R/n/'work/private/trial-requests').glob('*.json')
    r,suite=active(n)
    require(raw(path)==raw(C/n/'request.json') and r.gid==goal and not (r.folder/'acceptance.json').exists(),'identity or acceptance')
    print(n,goal,'authorized, seven seats, 36 files, no acceptance')
    r.unsigned=False
    plan,_,out=r.trial(1,'')
    assert plan['trial']==path.stem and 1<=len(r.calls)<=4
    assert len(out)==1
    account(r,executions=1)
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
    assert sha(raw(C/'baseline'/(n+'.log')))==proof['negativeSHA256']
    for k,data in proof['rawLogs'].items():assert raw(C/n/k).decode()==data
    (C/n/'decision.json').write_bytes(raw(path.with_suffix('.decision')))
    (C/n/'review.hex').write_text(sig.hex()+'\n')
