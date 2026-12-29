"""Offline only. Check the frozen observations against the published report case."""
from pathlib import Path
import json, hashlib, re, datetime
D=Path(__file__).parent
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
def check():
    assert __debug__
    for line in (D/'SHA256SUMS').read_text().splitlines():
        digest, name=line.split('  ')
        assert Path(name).name==name and sha((D/name).read_bytes())==digest
    raw=(D/'baseline.json').read_bytes()
    assert sha(raw)=='b13625137a98f32ded2f11afd0d4bcb3d084e16471ea385ab827c82887aae699'
    r=json.loads(raw)
    assert r['package']==dict(revision='b29ae860a77c7e9936c0b17bdc768b2795a60a25',mode='linux-project-v1',files=259,manifestSha256='4b9bdeab9905a7841b3656bed21eb8762594f55046cb7c64d94cc6af620477a9')
    assert r['archive']=='7c6d53cea6da447fd1b4e150c97ecd4ae86995fe1cf67676ec7a04744fd5d660'
    assert len(set(r['keyHashes'].values()))==2
    assert r['liveDispatch']==[False,False]
    base={'src/title.ts':"export const label = '月报';\n",'README.md':'Weekly report labels.\n'}
    changed={k:v.replace('月报','周报') for k,v in base.items()}
    assert base==r['fixture']
    assert {k:sha(v.encode()) for k,v in base.items()}==r['originals']
    g,=r['changes']
    assert re.fullmatch(r'g-[a-f0-9]{10}',g)
    assert {k:sha(v.encode()) for k,v in changed.items()}==r['changes'][g]==r['copy']
    assert r['issued']==dict(limit=4,goals=[dict(goal=g,stage='等待工程作者 · 第 1 轮')])
    assert r['before']==r['after']==r['restarted']==dict(limit=4,goals=[dict(goal=g,stage='等待独审 · 第 1 轮')])
    assert r['beforeHash']==r['afterHash'] and set(r['afterHash'])=={'order-1.json','trial-1.json'}
    assert [x['command'] for x in r['commands']]==['check','identity','identity','orders','inspect','checkout','submit','orders','inspect','orders','orders']
    assert [x['rc'] for x in r['commands']]==[0,0,0,0,1,0,0,0,0,0,0]
    times=[datetime.datetime.fromisoformat(v) for v in (r['start'],*[x['at'] for x in r['commands']],r['finish'])]
    assert times==sorted(times)
    assert 6000<=r['negativeWindow']['ms']<=(times[9]-times[8]).total_seconds()*1000
    assert r['negativeWindow']['checks']>0
    assert r['signedDecision'] is r['accepted'] is False
    print('旧包一张单。独立副本两文件逐字节符合预期。领件前、手动领件后和重启仍为',r['after']['goals'][0]['stage'])
if __name__=='__main__':check()
