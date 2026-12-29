"""Reconstruct every pending approval at its current lease-history wave. Never sign."""
from verify import *

n=sys.argv[1]
trial=raw(C/n/'request.json')
expected=sha(trial)
r,_=active(n)
checks=r.pr/'review-requests'
pending=sorted(q for q in checks.glob('*.json') if not q.with_suffix('.sig').exists())
assert pending
meta=read(r.folder/'meta.json')
assert meta['status']=='awaiting_review'
plan,row,outputs=r.trial(1,'')
assert plan['trial']==expected and row['decision']=='pass'
account(r,executions=len(meta['delegation']['history']))
for key,body in outputs.items():
    assert body==raw(T/n/key.removeprefix('candidate/'))
if len(outputs)>1:
    outputs['manifest.json']=pretty({k:sha(v) for k,v in outputs.items()})
for q in pending:
    inspect(q,C/('reviewer-'+n+'.json'),False,goals[n],expected)
    data=raw(q)
    req=p.parse(data)
    file,=req['output']
    key=file.removeprefix('work/'+goals[n]+'/')
    assert outputs[key]==raw(r.folder/'files'/file)
    assert sha(outputs[key])==req['check']['output_sha256']
    for sig in sorted(checks.glob('*.sig')):
        other=sig.with_suffix('.json')
        prior=raw(other)
        assert sha(prior)==sig.stem and prior==raw(C/('review-'+sig.stem[:12]+'.json'))
        r.verifier.verify(raw(sig),prior)
        old=p.parse(prior)
        if old['output']==req['output']:
            before=old['check']
            after=p.parse(data)['check']
            first=before['bundle'].pop('history_ref')
            second=after['bundle'].pop('history_ref')
            assert before==after and first!=second
            print('Only participant history changed for',key,first,second)
    print('Exact tested output',key,sha(outputs[key]))
    print(n,q.stem,req['check']['bundle']['history_ref'])
    target=C/('review-'+q.stem[:12]+'.json')
    if target.exists():assert raw(target)==data
    else:target.write_bytes(data)
assert read(r.folder/'meta.json')==meta
