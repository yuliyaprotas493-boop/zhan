"""Read-only record check. Compare reviewer files with independently trusted public identity files first."""
import json, re
from pathlib import Path
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
C=Path(__file__).resolve().parent
def sha(data):return sha256(data).hexdigest()
def encode(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def read(path):return json.loads(path.read_bytes())
if not __debug__:raise SystemExit('assertions required')
cases={'theme40':23,'blank40':21}
goals=read(C/'goals.json')
assert set(cases)==set(goals) and len(set(goals.values()))==len(cases)
assert len({read(C/f'reviewer-{n}.json')['public_key'] for n in goals})==len(cases)
freeze=(C.parent/'round22/frozen/field21-23-precommit.log').read_text().splitlines()
spent=0
for n,goal in goals.items():
    suite=C.parent/f'round22-audit/blind{cases[n]}'
    for key in ['SHA256SUMS','wish.txt']:
        assert f"{sha((suite/key).read_bytes())}  field{cases[n]}/{key}" in freeze
    for line in (suite/'SHA256SUMS').read_text().splitlines():
        digest,key=line.split()
        assert sha((suite/key).read_bytes())==digest
        if key.endswith('.png'):
            assert sha((C/'baseline'/(n+'-'+Path(key).name)).read_bytes())==digest
    assert (C/'baseline'/(n+'.log')).read_bytes().strip()==(suite/'evidence/FAIL.txt').read_bytes().strip()
    assert read(C/(n+'-submit.log'))==dict(chromium='156.0.8078.79',id=goal,number=cases[n],
        sha256=sha((suite/'wish.txt').read_bytes()),status=200,posts=['goals'],outside=0)

    case=C/n
    assert read(C/f'reviewer-{n}.json')['member']=='mem_r28_audit_'+n
    assert len(bytes.fromhex(read(C/f'reviewer-{n}.json')['public_key']))==32
    assert not (case/'development-stop.json').exists()
    text=(case/'replay.log').read_text()
    assert f'Authority {n} {goal} 36 originals, seven seats, mandate ' in text
    rows=re.findall(r'^Settled proposal-1-(\d+) \w+ (\d+) [0-9a-f]{64}$',text,re.MULTILINE)
    usage=re.findall(r'^Usage proposal-1-(\d+) prompt (\d+) completion (\d+)$',text,re.MULTILINE)
    assert rows and [int(i) for i,_ in rows]==list(range(1, len(rows)+1))
    assert [(i,int(amount)) for i,amount in rows]==[(i,int(p)+int(c)) for i,p,c in usage]
    charges=[int(amount) for i,amount in rows]
    assert f"Ledger {{'spent': {sum(charges)}, 'unknown_usage': 0, 'settled': {len(rows)}}} limits 12 49152" in text
    trial=(case/'request.json').read_bytes()
    h=sha(trial)
    t=json.loads(trial)
    assert t['goal']==goal and t['protocol']=='zhan.change.trial.v2' and encode(t)==trial
    proof=(C/('trial-'+h[:12]+'.json')).read_bytes()
    evidence=json.loads(proof)
    trust=read(C/('reviewer-'+n+'.json'))
    assert t['reviewer']==trust and trust['member']!=t['author']
    verifier=Ed25519PublicKey.from_public_bytes(bytes.fromhex(trust['public_key']))
    signed=read(case/'decision.json')
    row=signed['record']
    verifier.verify(bytes.fromhex(signed['signature']),encode(row))
    assert row==dict(request=h,evidence=sha(proof),decision='pass',reason=evidence['reason'])
    assert evidence['decision']=='pass' and evidence['requestOriginal'].encode()==trial and evidence['requestSHA256']==h
    assert evidence['scope']==dict(read(C/f'{n}-service.json'),order=n,goal=goal)
    assert t['original'].encode()==(suite/'wish.txt').read_bytes() and t['round']==1 and len(t['sources'])==36
    assert evidence['testSHA256']==sha((suite/'check.py').read_bytes())
    methods=evidence['methods']
    logs=evidence['rawLogs']
    assert type(methods) is list and methods and all(type(s) is str and s.strip() for s in methods)
    assert type(logs) is dict and all(k.strip() and type(v) is str for k,v in logs.items()) and any(v.strip() for v in logs.values())
    for name,data in logs.items():assert (case/name).read_bytes()==data.encode()
    for name,digest in evidence['images'].items():assert sha((case/name).read_bytes())==digest
    assert sha((C/'extra.py').read_bytes())==evidence['extraSHA256']
    if n=="blank40":
        assert sha((C/"blank.py").read_bytes())==evidence["blankSHA256"]
        assert logs["extra.log"].count("Synthetic React control")==10
    assert sha((C/'baseline'/(n+'.log')).read_bytes())==evidence['negativeSHA256']
    requests=[f for f in C.glob('review-*.json') if read(f)['trial']==h]
    outputs=dict(t['outputs'])
    assert len(requests)==(1 if len(outputs)==1 else 2*len(outputs)+1)
    if len(outputs)>1:
        outputs['manifest.json']=sha((json.dumps(outputs,sort_keys=True,ensure_ascii=False,indent=2)+'\n').encode())
    waves={}
    reviewed={}
    for request in requests:
        packet=request.read_bytes()
        short=sha(packet)[:12]
        assert request.name=='review-'+short+'.json'
        verifier.verify(bytes.fromhex((case/(short+'.hex')).read_text()),packet)
        req=read(request)
        check=req['check']
        assert req['public_key']==trust['public_key'] and check['key']['goal_id']==goal
        assert check['authorship']['independentEvidence']==sha(proof)
        assert check['authorship']['decision']==sha(encode(signed))
        assert req['scope']==t['scope'] and req['original']==t['original'] and req['acceptance']==t['acceptance']
        calls=check['authorship']['calls']
        assert 1<=len(calls)<=4 and [c['tokens'] for c in calls]==charges
        output,=req['output']
        prefix='work/'+goal+'/'
        assert output.startswith(prefix)
        key=output[len(prefix):]
        assert check['output_sha256']==outputs[key]
        history=check['bundle'].pop('history_ref')
        assert reviewed.setdefault(key,check)==check
        wave=waves.setdefault(history,set())
        assert key not in wave
        wave.add(key)
    assert set(outputs) in waves.values()
    if 'manifest.json' in outputs:
        assert len(waves)==2 and set(t['outputs']) in waves.values()
    spent+=sum(charges)
    assert evidence['zipSHA256'] in logs['package.log']
    assert all(logs[x].strip().endswith('PASS') for x in ('frozen.log','extra.log'))
    final=(C/(n+'-final.log')).read_text()
    assert 'no acceptance' in final and all('Completed '+k+' '+v in final for k,v in outputs.items())
    assert f"Ledger {{'spent': {sum(charges)}, 'unknown_usage': 0, 'settled': {len(charges)+len(outputs)}}}" in final
    offline=(C/(n+'-offline.log')).read_text()
    assert h in offline and sha(proof) in offline and all(v in offline for v in outputs.values())
    forward=sha(t['patch'].encode())
    trip=(C/(n+'-roundtrip.log')).read_text().splitlines()
    assert len(trip)==4
    for width in (390,1366):
        assert f"{n} {width} forward {forward} 36 files matched" in trip
        reverse,=(l.split()[3] for l in trip if l.startswith(f"{n} {width} reverse "))
        assert len(reverse)==64 and reverse in offline and forward in offline
    print(n,'signed trial and file records, logs and images match',sha(proof))
print('Recorded proposal tokens across all orders',spent)
