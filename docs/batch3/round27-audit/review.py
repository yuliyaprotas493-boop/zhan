"""Reconstruct the single-file approval packet without signing or changing host data."""
from verify import *
for n in sys.argv[1:]:
    verify_package()
    q,=(R/n/'work/private/review-requests').glob('*.json')
    expected=sha(raw(C/n/'request.json'))
    inspect(q,C/('reviewer-'+n+'.json'),False,goals[n],expected)
    r,_=active(n)
    plan,row,outputs=r.trial(1,"")
    assert plan["trial"]==expected and row["decision"]=="pass"
    account(r,executions=1)
    print(n,q.stem,read(q)['output'])
    out=read(C/n/'request.json')['outputs']
    assert len(out)==1
    for k,v in out.items():
        data=raw(R/n/'work/goals'/goals[n]/'files/work'/goals[n]/k)
        assert sha(data)==v and data==raw(T/n/k.removeprefix('candidate/'))
        print('Exact tested output',k,v)
    (C/('review-'+q.stem[:12]+'.json')).write_bytes(raw(q))
