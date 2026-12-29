"""Read-only record check. Compare reviewer files with independently trusted public identity files first."""
import json
from pathlib import Path
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
C=Path(__file__).resolve().parent
def sha(data):return sha256(data).hexdigest()
def encode(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def read(path):return json.loads(path.read_bytes())
for n,goal in read(C/'scope.json')['goals'].items():
    case=C/n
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
    methods=evidence['methods']
    logs=evidence['rawLogs']
    assert type(methods) is list and methods and all(type(s) is str and s.strip() for s in methods)
    assert type(logs) is dict and all(k.strip() and type(v) is str for k,v in logs.items()) and any(v.strip() for v in logs.values())
    for name,data in logs.items():assert (case/name).read_bytes()==data.encode()
    for name,digest in evidence['images'].items():assert sha((case/name).read_bytes())==digest
    assert sha((C/'extra.py').read_bytes())==evidence['extraSHA256']
    assert sha((C/'baseline'/(n[:-2]+'.log')).read_bytes())==evidence['negativeSHA256']
    request,=(f for f in C.glob('review-*.json') if read(f)['trial']==h)
    packet=request.read_bytes()
    assert request.name=='review-'+sha(packet)[:12]+'.json'
    verifier.verify(bytes.fromhex((case/'review.hex').read_text()),packet)
    req=read(request)
    assert req['public_key']==trust['public_key'] and req['check']['key']['goal_id']==goal
    assert req['check']['authorship']['independentEvidence']==sha(proof)
    assert req['check']['authorship']['decision']==sha(encode(signed))
    output,=t['outputs']
    assert req['output']==['work/'+goal+'/'+output] and req['check']['output_sha256']==t['outputs'][output]
    print(n,'signed trial and file records, logs and images match',sha(proof))
