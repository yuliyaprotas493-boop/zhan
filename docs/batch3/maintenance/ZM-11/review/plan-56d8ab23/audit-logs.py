from pathlib import Path
from hashlib import sha256
import json
def read(p):return json.loads(Path(p).read_bytes())
D=Path(__file__).parent
j=read('result.json')
b=read('../baseline/result.json')
c=read(D/'comparison.json')
assert j['revision']==c['candidate'] and j['package']=='ffe97495d1d8d5eaeb97fb98ec5a0567b73ea69bc377203dd084615920ce526f'
assert j['criteria']==c['criteriaSha256'] and j['wish']==c['wish'] and b['revision']==c['baseline']
print(j['revision'],j['package'])
for item in ['browser.log','recompute.log','result.json']:
    print(item,sha256(Path(item).read_bytes()).hexdigest())
assert len(j['sessions'])==2
for s,o,size in zip(j['sessions'],b['sessions'],[(1280,844,False),(320,568,True)]):
    assert (s['width'],s['height'],s['touch'])==size
    assert s['source']==o['source'] and s['exit']==0 and not s['errors'] and not s['defects']
    assert s['before']==s['after']==dict(personalSpace='discussion-only',goals=[],limit=0)
    assert s['writes']==['/api/stage-e/launch'] and s['operatorReceipts']==0
    assert s['reads']==dict(directory=15,profile=13)
    assert s['frozenNameCheck']['thirdIdentity'] and s['frozenNameCheck']['digest']==sha256(Path('../../../ZM-01/acceptance/frozen/check.py').read_bytes()).hexdigest()
    assert sum(map(len,s['source'].values()))==26
    for g,group in s['source'].items():
        assert len(group)==len(s['roster'][g])
        for x,row,old in zip(group,s['roster'][g],o['roster'][g]):
            assert x['name']==row['name'] and not row['overflow']
            assert x['purpose'] in row['text'] and row['text'].replace(x['purpose']+'\n','')==old['text']
    print(size,'26 份职责与原名册相符，删除职责行后与原显示文字相同。')
    assert len(s['queries'])==14
    for q in s['queries']:
        kind,t=q['kind'],q['text']
        assert not q['duringFilter']
        assert q['actual']=={g:[x['name'] for x in group if t in x[kind]] for g,group in s['source'].items()}
        print(kind,t or '(清空)',sum(map(len,q['actual'].values())),q.get('status',''))
    assert len(s['profiles'])==12 and sum(p['kind']=='purpose' for p in s['profiles'])==9
    for p in s['profiles']:
        assert p['focusAndRowsRestored'] and p['profileMatched']
        assert p['identitySource']==('founder' if p['group']=='seats' else 'id')
        x,=[x for x in s['source'][p['group']] if x['name']==p['name']]
        assert x['purpose']==p['purpose'] and p['query'] in x[p['kind']]
    assert [p['name'] for p in s['profiles'] if p['query']=='授权项目']==[f'文件核验员 {i}' for i in range(1,5)]
    print('13 次档案读取，其中 9 次按职责打开，4 位文件核验员逐个核对。筛选期间无请求，唯一写请求为本机 launch。工单及本地执行回执均为 0。')
