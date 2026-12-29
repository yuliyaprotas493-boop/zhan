from pathlib import Path
from hashlib import sha256
import json, re,sys
BASE=Path(__file__).resolve().parent
def digest(path):return sha256(path.read_bytes()).hexdigest()
def verify(d):
    path=BASE/d
    j=json.loads((path/'result.json').read_text())
    assert j.get('completed'),d
    assert j['commands'][0]['command']=='check'
    assert j['browser'] and j['fixture'] is True and j['previewAllSourcesAndIdentities']
    assert not j['pageErrors'] and not j['blocked']
    assert not [r for r in j['requests'] if r['status']!=200]
    expected=['launch','deliberations','projects','prepare','create','launch','continue','launch']
    if j['case']=='existing':
        assert j['beforeConfirm']==j['beforeIdea']=={'goals':[],'limit':4}
        expected=['launch','preview','create','launch','return','launch','deliberations','projects','preview','open','launch','continue','launch']
    assert [r['op'] for r in j['requests']]==expected
    assert not any(s.get('exit')!=0 for s in j['sessions'])
    assert not any(s['documentOverflow'] for s in j['screens'].values())
    assert len(list(path.glob('*.png')))==len(j['screens'])
    assert j['testPublicKeys']['engineer']!=j['testPublicKeys']['reviewer']
    assert j['unchangedOrder'] and j['unchangedOriginals'] and not j['userAcceptance'] and not j['reviewDecision']
    goal,=j['issued']['goals']
    last,=j['end']['goals']
    assert j['issued']['limit']==j['end']['limit']==4
    assert goal['goal']==last['goal']==j['checkout']['goal']==j['inspection']['goal']
    assert '等待独审' in last['stage']
    assert j['wish']==j['checkout']['original']==j['inspection']['original']
    assert j['sources']==j['checkout']['files']==j['inspection']['independentOriginals']
    assert j['submitted']['files']==j['inspection']['files']
    assert j['submitted']['files']['README.md']==j['sources']['README.md']
    assert j['end']['limit']-len(j['end']['goals'])==3
    assert len([op for op in j['commands'] if op['command']=='submit'])==1
    assert len([op for op in j['commands'] if op['command']=='inspect'])==1
    assert j['submitted']['files']['src/title.ts']!=j['sources']['src/title.ts']
    assert j['submitted']['files']['src/title.ts']==sha256(j['fixtureFiles']['src/title.ts'].replace('月报','周报').encode()).hexdigest()
    assert not [e for e in j['commands'] if e['exit']!=0 or e['command'] not in ('check','identity','orders','checkout','submit','inspect')]
    assert all('launch=' not in str(v) and '/workspace/' not in str(v) and 'http://' not in str(v) for v in j.values())
    show={k:j[k] for k in ('case','width','height','buttonsFromSavedIdea','buttonsFromHome','trialWaitMs')}
    show['dir']=d
    show['actions']=[a['label'] for a in j['actions'] if a['phase'] in ('dispatch','relay') and a['kind'] in ('navigate','confirm')]
    assert len(show['actions'])==j['buttonsFromSavedIdea']
    for group in ('navigation','confirmations','choices','fields'):
        show[group]=sum(j['counts'].get(k,{}).get(group,0) for k in ('dispatch','relay'))
    show['goal']=goal['goal']
    show['stage']=last['stage']
    final=next(reversed(j['screens'].values()))['text']
    show['finalView']=final[-1]
    show['visibleReview']=any('独审' in s for s in final)
    show['scriptSha256']=digest(path/'route.py')
    print(d,show['buttonsFromSavedIdea'],show['goal'],show['stage'],show['finalView'])
    return show
def main():
    assert digest(BASE/'criteria.md')==(BASE/'criteria.sha256').read_text().split()[0]
    names=sys.argv[1:] or [p.name for p in sorted(BASE.glob('baseline-*')) if p.is_dir()]
    data=[verify(d) for d in names]
    if len(names)==4:
        assert len({j['scriptSha256'] for j in data})==1
        assert {(j['case'],j['width']) for j in data}=={('new',1280),('new',390),('existing',1280),('existing',390)}
        assert len({j['goal'] for j in data})==4
        raw=[json.loads((BASE/d/'result.json').read_text()) for d in names]
        assert len({(j['package']['revision'],j['archiveSha256'],j['browser']) for j in raw})==1
        out=dict(revision=raw[0]['package']['revision'],archiveSha256=raw[0]['archiveSha256'],browser=raw[0]['browser'],cases=data)
        (BASE/'baseline.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
