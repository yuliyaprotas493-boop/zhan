"""Read only. Compare pending file with the reviewed and rebuilt artifact."""
from verify import *
for n in sys.argv[1:]:
    q,=(R/n/'work/private/review-requests').glob('*.json')
    expected=sha(raw(C/n/'request.json'))
    inspect(q,C/('reviewer-'+n+'.json'),False,goals[n],expected)
    print(n,q.stem,read(q)['output'])
    for k,v in read(C/n/'request.json')['outputs'].items():
        data=raw(R/n/'work/goals'/goals[n]/'files/work'/goals[n]/k)
        assert sha(data)==v and data==raw(T/n/k.removeprefix('candidate/'))
        print('Exact tested output',k,v)
