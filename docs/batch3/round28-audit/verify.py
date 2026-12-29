"""Narrow adaptation of the previous provenance checks to public controls #21–23."""
from pathlib import Path
import os,sys,subprocess,shutil,zipfile,json,types
C=Path(__file__).resolve().parent
D=C.parent/'round22-audit'
R=Path('/opt/zhan-history/site-09')
from baseline import T, CASES
from package import service, package, sealed, case
env=dict(service,goals=json.loads((C/'goals.json').read_text()))
K=R/env['folder']/'zhan-local'
sys.path[:0]=[str(D),str(K/'backend')]
cases=CASES
goals=env['goals']
assert set(goals)<=set(cases) and len(set(goals.values()))==len(goals)>0
if not __debug__: raise SystemExit('assertions required')
def verify_package():
    assert read(K/'manifest.json')['revision']==env['revision']
    bundle=K.parent/(K.parent.name+'.zip')
    assert sha(raw(bundle))==env['sha256']
    package(bundle,env['revision'])
def changed(s,a,b):
    assert s.count(a)==1
    return s.replace(a,b)
p=types.ModuleType('proposal_audit')
p.__file__=str(D/'proposal_audit.py')
sys.modules[p.__name__]=p
s=Path(p.__file__).read_text()
s=s[:s.index('        if self.trust in (read')] + '''        if self.root.name in goals and self.trust == read(C/("reviewer-"+self.root.name+".json")):
            self.revision = BLIND8_BASE
        else: raise ValueError("unknown case")
''' + s[s.index('        if self.revision in {BLIND8_BASE'):]
s=changed(s,'protocol="zhan.change.trial.v1"','protocol="zhan.change.trial.v2"')
s=changed(s,'TemporaryDirectory(dir=HERE)','TemporaryDirectory(dir=T)')
s=changed(s,'        verdict = read(loc/', '''        if self.unsigned:
            require(not (loc/(h+".decision")).exists(), "already decided")
            return dict(**plan,trial=h), None, outputs
        verdict = read(loc/''')
s=changed(s,'raw(HERE / ("trial-"','raw(C / ("trial-"')
s=s[:s.index('            elif self.mandate["authorVersion"]==32:')] + """
            elif self.mandate["authorVersion"]==version:
                job=self.root.name
                suite=HERE/("blind"+str(public[job]))
                require(self.revision==BLIND8_BASE and self.trust==read(C/("reviewer-"+job+".json"))
                        and raw(suite/"wish.txt")==trial["original"].encode()
                        and proof["testSHA256"]==sha(raw(suite/"check.py"))
                        and proof["extraSHA256"]==sha(raw(C/"extra.py"))
                        and (job!="blank40" or proof["blankSHA256"]==sha(raw(C/"blank.py")))
                        and proof["rawLogs"]["frozen.log"].strip().endswith("PASS")
                        and proof["rawLogs"]["extra.log"].strip().endswith("PASS")
                        and raw(loc/(h+".evidence"))==evidence,"public regression mismatch")
                test="blind32"
""" + s[s.index('            elif self.mandate["authorVersion"]==31:'):]
p.__dict__.update(C=C,T=T,goals=goals,public=cases,version=service["version"])
exec(compile(s,p.__file__,'exec'),p.__dict__)
p.Review.unsigned=False
from delivery_audit import authorize,inspect,history
from proposal_audit import sha,read,raw,require,pretty
def active(n, stopped=False):
    assert n==case
    verify_package()
    suite=D/f'blind{cases[n]}'
    sealed(str(cases[n]),suite)
    path,=(R/n/'work/goals').glob('g-*/mandate.json')
    public=C/('reviewer-'+n+'.json')
    require(raw(public)==raw(R/public.name),'reviewer')
    r=p.Review(path,public)
    authorize(r,historical=stopped)
    require(r.gid==goals[n] and r.body['text'].encode()==raw(suite/'wish.txt') and r.mandate['authorVersion']==service["version"],'scope')
    require(r.mandate['reviewProtocol']=='zhan.change.trial.v2' and r.mandate['team']['review']['seat']=='core.review','review protocol')
    require({str(x.relative_to(r.project)) for x in r.project.rglob('*') if x.is_file()}==set(r.files),'unexpected project files')
    require(r.policy['calls']==12 and not r.mandate.get('comparisons'),'scope')
    print('Authority',n,r.gid,'36 originals, seven seats, mandate',p.digest(r.mandate))
    return r,suite

def account(r,executions=0):
    bills=list(r.money.execute('SELECT pool,charged,status,dispatch_state,pending,conflict FROM leases'))
    assert len(history(r,r.scope)['participants'])==len(r.calls)+executions==len(bills)>0
    assert sorted(tuple(row) for row in bills if row['pool']=='proposal')==sorted(
        ('proposal',c['tokens'],'settled','settled',0,None) for c in r.calls)
    assert all((b['status'],b['dispatch_state'],b['pending'],b['conflict'])==('settled','settled',0,None) for b in bills)
    for call in r.calls:
        key=r.rec("receipt",call["receipt"])["key"]
        file=r.pr/"units"/p.digest(key)/"runtime/receipts"/(key["invocation_id"]+".json")
        assert sha(raw(file))==call["sha256"]
        counts=read(file)["counts"]
        assert counts["prompt"]+counts["completion"]==counts["total"]==call["tokens"]
        print("Usage",call["unit"],"prompt",counts["prompt"],"completion",counts["completion"])
    spent=sum(c['tokens'] for c in r.calls)
    budget=p.one(r.money,"SELECT value FROM limits WHERE name = 'tokens'")['value']
    totals=p.one(r.money,"SELECT spent,unknown_usage,settled FROM totals WHERE id = 1")
    assert totals==dict(spent=spent,unknown_usage=0,settled=len(bills))
    assert spent<=budget and len(bills)<=r.policy['calls'] and sum(x['charged'] for x in bills)==spent
    print('Ledger',totals,'limits',r.policy['calls'],budget)
    print([tuple(x) for x in bills])

def check(n):
    r,suite=active(n)
    path,=(r.pr/'trial-requests').glob('*.json')
    assert not any((r.folder/x).exists() for x in ['approved-plan.json','files','decision-1.json'])
    r.unsigned=True
    plan,_,out=r.trial(1,'')
    require(path.stem==plan['trial'] and 1<=len(r.calls)<=4,'trial mismatch')
    account(r)
    print(n,r.gid,path.stem,list(out))
    return path,out,suite
