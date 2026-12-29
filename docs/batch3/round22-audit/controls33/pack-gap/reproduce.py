"""Reproduce the unmodified pack failure. No new decision, signature or bundle."""
import json, subprocess, sys, traceback, zipfile
from pathlib import Path
from hashlib import sha256

HERE=Path(__file__).resolve().parent
C=HERE.parent
R=Path('/opt/zhan-history/site-09')
K=R/'zhan-v9-4e7ce06/zhan-local'
cli=K/'scripts/zhan_change_proof.py'
kit=K.parent/'zhan-v9-4e7ce06.zip'
def sha(data): return sha256(data).hexdigest()
assert sha(kit.read_bytes())=='fe7e4ad5919342bb77009305267a793a1b44f6bc7ba47484ced31b04657aa363'
with zipfile.ZipFile(kit) as z:
    for name in z.namelist(): assert z.read(name)==(K.parent/name).read_bytes()
print('Kit',sha(kit.read_bytes()),'entries',len(z.namelist()))
sys.path.insert(0,str(K/'backend'))
from stage_e import change_proof as proof
print('CLI',sha(cli.read_bytes()),'verifier',sha(Path(proof.__file__).read_bytes()))
for n in ['fold34','show34','ctrl34']:
    private=R/n/'work/private'
    trial,=(private/'trial-requests').glob('*.json')
    review,=(private/'review-requests').glob('*.json')
    evidence=C/('trial-'+trial.stem[:12]+'.json')
    identity=C/('reviewer-'+n+'.json')
    changes=R/n/'export390/changes.zip'
    out=HERE/(n+'.zip')
    assert not out.exists()
    cmd=[sys.executable,'-IB',str(cli),'--trusted',str(identity),'pack','--trial',str(trial),'--checks',str(review),'--evidence',str(evidence),'--changes',str(changes),'--output',str(out)]
    print(n,' '.join(cmd))
    paths={'trial.json':trial,'trial.decision':trial.with_suffix('.decision'),'evidence.json':evidence,'changes.zip':changes,
           'review/'+review.name:review,'review/'+review.stem+'.sig':review.with_suffix('.sig')}
    files={k:v.read_bytes() for k,v in paths.items()}
    for k,v in files.items():print(k,sha(v),len(v))
    assert files['trial.json']==(C/n/'request.json').read_bytes()
    assert files['trial.decision']==(C/n/'decision.json').read_bytes()
    assert review.read_bytes()==(C/('review-'+review.stem[:12]+'.json')).read_bytes()
    assert review.with_suffix('.sig').read_bytes()==bytes.fromhex((C/n/'review.hex').read_text())
    run=subprocess.run(cmd,capture_output=True)
    print('exit',run.returncode,'stdout',repr(run.stdout.decode()),'stderr',repr(run.stderr.decode()),'output exists',out.exists())
    assert run.returncode==1 and not out.exists()
    trusted=proof._json(identity.read_bytes())
    assert identity.read_bytes()==(R/identity.name).read_bytes()
    try: proof._verify(files,trusted)
    except KeyError as error:
        traceback.print_exc(file=sys.stdout)
        assert error.args==('methods',)
    else: raise AssertionError('unexpected verifier outcome')
    # Check remaining predicates separately without changing any input to the verifier.
    t=proof._json(files['trial.json'])
    decision=proof._json(files['trial.decision'])
    row=decision['record']
    e=proof._json(files['evidence.json'])
    assert 'methods' not in e and type(e['rawLogs']) is dict and e['rawLogs']
    assert set(t)=={'protocol','reviewer','author','goal','round','scope','plan','baseline','original','acceptance','patch','sources','outputs','understanding','rationale'}
    assert t['protocol']=='zhan.change.trial.v1' and t['reviewer']==trusted
    assert type(t['author']) is str and t['author'].strip() and t['author']!=trusted['member']
    assert proof.re.fullmatch('g-[a-f0-9]{10}',t['goal']) and type(t['round']) is int and t['round']==1
    assert set(t['scope'])=={'org_id','project_id','project_root_digest'}
    assert all(proof._HEX.fullmatch(v) for v in (t['scope']['project_root_digest'],t['plan'],t['baseline']))
    assert 1<=len(t['original'].strip())<=1024 and type(t['patch']) is str and t['patch']
    assert type(t['acceptance']) is list and t['acceptance'] and all(type(s) is str and s.strip() for s in t['acceptance'])
    assert type(t['sources']) is dict and len(t['sources'])==36 and type(t['outputs']) is dict and len(t['outputs'])==1
    assert all(proof.safe_path(k) and proof._HEX.fullmatch(v) for k,v in t['sources'].items())
    refs=dict(trial=row['request'],decision=proof.digest(decision),independentEvidence=row['evidence'])
    rows,units,manifest=proof._changes(files['changes.zip'],t,refs['trial'])
    raw=files['review/'+review.name]
    assert sha(raw)==review.stem
    proof.Ed25519PublicKey.from_public_bytes(bytes.fromhex(trusted['public_key'])).verify(files['review/'+review.stem+'.sig'],raw)
    req=proof._json(raw)
    assert proof._pretty(req)==raw
    records=[proof._review(req,t,refs,units,trusted)]
    assert proof._waves(records,units)==1
    assert all(v.read_bytes()==files[k] for k,v in paths.items())
    print('Independent remaining checks only, original bytes unchanged.',rows,'One review, one plan, one trace, one wave. Pack failed.')
