"""Verify sanitized observations using Python's standard library alone."""
from pathlib import Path
import datetime as dt
import sys,json,hashlib,re

def sha(v):
    return hashlib.sha256(v).hexdigest()
def timestamp(s):
    return dt.datetime.fromisoformat(s)
def expect(word):
    return {'src/title.ts':sha(("export const label = '"+word+"';\n").encode()),
            'README.md':sha(b'Weekly report labels.\n')}
def inspect(path):
    r=json.loads(path.read_bytes())
    assert r['complete']
    assert r['decision'] is False and r['acceptance'] is False
    assert r['script']==sha((Path(__file__).parent/'checks.py').read_bytes())
    assert r['exercisedSources']==r['samples']==r['independent']==r['originals']==expect('月报')
    assert r['basis']==r['final']
    assert len(set(r['keyHashes'].values()))==len(r['keyHashes'])
    events={ev['event']:ev for ev in r['events']}
    assert len(events)==len(r['events'])
    times=[timestamp(ev['at']) for ev in r['events']]
    assert times==sorted(times)
    assert timestamp(r['start'])<=times[0]<times[-1]<=timestamp(r['finish'])
    assert len(set(r['words'].values()))==len(r['words'])
    assert set(r['basis'])==set(r['changes'])==set(r['words'])
    commands=[op['command'] for op in r['commands']]
    assert all(op['rc']==0 for op in r['commands'])
    assert set(commands)<={'check','identity','checkout','submit','inspect','orders'}
    assert commands.count('submit')==commands.count('checkout')==len(r['words'])
    assert commands.count('identity')==len(r['keyHashes'])
    assert commands.count('orders')==len(r['snapshots'])
    for g,word in r['words'].items():
        assert r['changes'][g]==expect(word)
        pointer=json.dumps(r['trialRefs'][g]).encode()
        assert r['basis'][g]['trial-1.json'] in [sha(pointer),sha(pointer+b'\n')]
        assert r['basis'][g]['trial-1.json']==events['trial-'+word]['digest']
        assert r['basis'][g]['order-1.json']==events['issued-'+word]['digest']
        assert events['trial-'+word]['goal']==events['issued-'+word]['goal']==g
    cases=r['cases']
    for name,case in cases.items():
        assert events['begin-'+name]['at']<=events['end-'+name]['at']
        if case['rc']==0:
            for item in case['orders']:
                assert item['round']==1 and item['goal'] in r['words']
                if item['status'] in ('received','existing'):
                    assert item['trial']==r['trialRefs'][item['goal']]
        if 'before' in case:
            assert case['before']==case['after']
            assert case['rc']>0 or all(x['status'] in ('attention','skipped') for x in case['orders'])
    def snap(label,claimed):
        s=r['snapshots'][label]
        assert s['orders']['limit']==4
        expected={}
        for g in claimed:
            ref=r['trialRefs'][g]
            expected.update({ref+'/'+p:h for p,h in r['changes'][g].items()})
        assert s['box']['files']==expected
        assert {it['goal'] for it in s['orders']['goals'] if it['stage']=='独审方已接件，等待实测 · 第 1 轮'}==set(claimed)
        return {item['goal']:item['stage'] for item in s['orders']['goals']}
    if r['mode']=='rights':
        g,=r['words']
        assert r['liveDispatch']==[False,False]
        assert len(r['keyHashes'])==3
        assert snap('author',[])=={g:'等待工程作者 · 第 1 轮'}
        assert snap('before-race',[])=={g:'等待独审 · 第 1 轮'}
        assert commands.count('inspect')==0
        for n in ['default','zero','one-second']:assert cases[n]['orders']==[dict(goal=g,round=1,status='waiting')]
        assert events['begin-stop-after-start']['at']<events['stop-set']['at']<events['trial-周报']['at']<events['stop-removed']['at']
        for n in ['stopped','author-identity','wrong-key','changed-readme','changed-title','missing-readme','missing-title','public-dir','unrelated-file','invalid--1','invalid-3601','invalid-0.5','no-selector','both-selectors','other-inbox','edited-copy','lost-copy-file','missing-copy','other-after-loss']:
            assert 'before' in cases[n],n
        names=['race-goal','race-current']
        for n in names:
            assert events['begin-'+n]['at']<=events['overlap']['at']<=events['end-'+n]['at']
        assert [row['goal'] for item in cases.values() for row in item.get('orders',[]) if row['status']=='received']==[g]
        assert sum(row['status']=='received' for n in names for row in cases[n].get('orders',[]))==1
        assert snap('race',[g])==snap('restarted',[g])
        assert r['unchangedCopyOnRetry']
        for n in ['repeat','restarted']:assert cases[n]['orders'][0]['status']=='existing'
    else:
        assert r['liveDispatch']==[False,False,False] and commands.count('inspect')==1
        assert r['manual']==expect('年报')
        a,b,c=r['words']
        assert snap('pair',[])=={a:'等待工程作者 · 第 1 轮',b:'等待工程作者 · 第 1 轮'}
        assert len(r['keyHashes'])==2
        if r['mode']=='scope':
            names=['issued-季报','begin-current-pair','trial-周报','first-received-before-later-order','issued-年报','trial-年报','orders-later-ready','trial-季报','end-current-pair']
            vals=[events[n]['at'] for n in names]
            assert vals==sorted(vals)
            assert snap('later-ready',[a])[c]=='等待独审 · 第 1 轮'
            assert snap('pair-only',[a,b])==snap('manual',[a,b])
            assert snap('manual',[a,b])[c]=='等待独审 · 第 1 轮'
            assert 'before' in cases['manual-first']
            assert cases['chosen-replay']['orders'][0]['status']=='existing'
            assert {row['goal']:row['status'] for row in cases['current-pair']['orders']}=={a:'received',b:'received'}
        else:
            assert r['mode']=='old-preparation'
            assert not cases and snap('dry',[])=={g:'等待独审 · 第 1 轮' for g in [a,b,c]}
    print(path.name,r['mode'],len(r['words']),'张工单',len(cases),'次接收命令',len(r['liveDispatch']),'次集成查询')
    return r
if __name__=='__main__':
    assert __debug__ and len(sys.argv)>1
    checked=[inspect(Path(p)) for p in sys.argv[1:]]
    keys=[k for r in checked for k in r['keyHashes'].values()]
    assert len(keys)==len(set(keys))
    assert len(set(r['archive'] for r in checked))==1
    assert len(set(r['package']['revision'] for r in checked))==1
