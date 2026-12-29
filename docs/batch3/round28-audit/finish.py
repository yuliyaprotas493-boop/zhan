"""Revalidate completion and each signed review without changing any project file."""
from verify import *
n=sys.argv[1]
goal=goals[n]
path,=(R/n/'work/private/trial-requests').glob('*.json')
r,suite=active(n)
require(raw(path)==raw(C/n/'request.json') and r.gid==goal and not (r.folder/'acceptance.json').exists(),'identity or acceptance')
print(n,goal,'authorized, seven seats, 36 files, no acceptance')
plan,row,out=r.trial(1,'')
assert plan['trial']==path.stem and row['decision']=='pass' and 1<=len(r.calls)<=4
count=len(out)
if count>1:
    out['manifest.json']=pretty({k:sha(v) for k,v in out.items()})
account(r,executions=len(out))
assert read(r.folder/'meta.json')['status']=='completed'
files=sorted((r.pr/'review-requests').glob('*.json'))
assert len(files)==(1 if count==1 else 2*count+1)
waves={}
for file in files:
    sig=raw(file.with_suffix('.sig'))
    r.verifier.verify(sig,raw(file))
    assert raw(file)==raw(C/('review-'+file.stem[:12]+'.json')) and sha(raw(file))==file.stem
    packet=read(file)
    assert packet['trial']==path.stem and packet['check']['key']['goal_id']==goal
    key=packet['output'][0].removeprefix('work/'+goal+'/')
    assert packet['check']['output_sha256']==sha(out[key])
    wave=packet['check']['bundle']['history_ref']
    waves.setdefault(wave,set()).add(key)
    (C/n/(file.stem[:12]+'.hex')).write_text(sig.hex()+'\n')
assert set(out) in waves.values()
if count>1:assert len(waves)==2 and set(out)-{'manifest.json'} in waves.values()
print('Verified',len(files),'review signatures in',len(waves),'history waves')
for k,v in out.items():
    assert raw(r.folder/'files/work'/goal/k)==v
    if k!='manifest.json':assert v==raw(T/n/k.removeprefix('candidate/'))
    print('Completed',k,sha(v))
report=path.with_suffix('.evidence')
assert raw(report)==raw(C/('trial-'+path.stem[:12]+'.json'))
proof=read(report)
for k,h in proof['images'].items():assert sha(raw(C/n/k))==h
assert sha(raw(C/'baseline'/(n+'.log')))==proof['negativeSHA256']
for k,data in proof['rawLogs'].items():assert raw(C/n/k).decode()==data
(C/n/'decision.json').write_bytes(raw(path.with_suffix('.decision')))
