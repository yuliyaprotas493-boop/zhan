"""Only read this evidence package. No application, account or network access."""
from pathlib import Path
import json,hashlib
base=Path(__file__).resolve().parent
raw=(base/'events.jsonl').read_text()
allrows=[json.loads(line) for line in raw.splitlines()]
def get(key):return [r for r in allrows if r['event']==key]
assert all(k not in raw for k in ('#launch','public_key','http://','https://','token=','/home/','/workspace/','private_key'))
for item in get('start')+get('probe'):
    assert item['revision']=='2abf4460caca1088297203e62bcee0c49f9887f8'
    assert item['script'] in [hashlib.sha256(p.read_bytes()).hexdigest() for p in (base/'scripts').glob('*.py')]
prior=get('probe')[0]['before']
assert len(prior)==5 and all(r['before']==prior for r in get('probe'))
assert get('unchanged')[-1]['after']==prior
assert {r['action'] for r in get('unchanged')}=={'mixed','rapid','switches','cold','visibility','partial'}
assert all(not r['failures'] for r in get('network'))
assert all(i in ('launch','events','deliberations','programs','preview','create','issue') for r in get('network') for i in r['posts'])
assert len(get('issued'))==2
assert [r['goal'] for r in get('issued')]==[r['goal'] for r in prior[-2:]]
assert sum(r['posts'].count('issue') for r in get('network'))==2
assert all(s['stats']['development_orders']==1 and s['stats']['development_reuse']==0 for s in prior)
for t in get('transitions')[0]['frames']:
    if t['on']:
        assert all(v==prior[0]['wish'] and t['term'] in v for v in t['rows'])
        if t['checking']:assert not t['rows'] and not t['status']
for item in get('assert'):
    assert item['count'] in (0,1)
for key in ['acceptedOffline','returnedOffline','acceptedOfflineBack','returnedOfflineBack','pausedQuery','hiddenQuery','withWaiting']:
    s=[x for x in get('service') if x['stage']==key][-1]
    assert s['blocked']==int(key.endswith('Offline'))
    assert any(x['progress']=='author' for x in s['projects'])
    expected=0 if key in ['returnedOffline','pausedQuery','hiddenQuery'] else 1
    assert sum(1 for x in s['projects'] if x['phase']=='returned')==expected
    if key!='withWaiting':assert [x for x in get('assert') if x['stage']==key][-1]['count']==expected
assert len(get('relations')[-1]['sections'])==3
print('OK',len(allrows),'events;',len(get('latency')),'delayed responses;',len(get('unchanged')),'completed checks')
