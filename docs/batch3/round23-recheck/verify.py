"""Narrow adaptation of the previous provenance checks to public controls #15, 17."""
from pathlib import Path
import os,sys,subprocess,shutil,zipfile,json,types
C=Path(__file__).resolve().parent
D=C.parent/'round22-audit'
R=Path('/opt/zhan-history/site-09')
T=Path('/tmp/r23-independent-36')
env=json.loads((C/'scope.json').read_text())
K=R/env['folder']/'zhan-local'
sys.path[:0]=[str(D),str(K/'backend')]
cases={'copy':15,'arrow':17}
goals=env['goals']
assert set(goals)=={k+'36' for k in cases}
def verify_package():
    assert read(K/'manifest.json')['revision']==env['revision']
    bundle=K.parent/(K.parent.name+'.zip')
    assert sha(raw(bundle))==env['sha256']
    with zipfile.ZipFile(bundle) as z:
        for k in z.namelist(): assert z.read(k)==raw(K.parent/k)
        print('Service package',env['sha256'],len(z.namelist()),'matched')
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
            elif self.mandate["authorVersion"]==34:
                job=self.root.name
                suite=HERE/("blind"+str(public[job[:-2]]))
                require(self.revision==BLIND8_BASE and self.trust==read(C/("reviewer-"+job+".json"))
                        and raw(suite/"wish.txt")==trial["original"].encode()
                        and proof["testSHA256"]==sha(raw(suite/"check.py"))
                        and proof["extraSHA256"]==sha(raw(C/"extra.py"))
                        and proof["rawLogs"]["frozen.log"].strip().endswith("PASS")
                        and proof["rawLogs"]["extra.log"].strip().endswith("PASS")
                        and raw(loc/(h+".evidence"))==evidence,"public regression mismatch")
                test="blind32"
""" + s[s.index('            elif self.mandate["authorVersion"]==31:'):]
p.__dict__.update(C=C,T=T,goals=goals,public=cases)
exec(compile(s,p.__file__,'exec'),p.__dict__)
p.Review.unsigned=False
from delivery_audit import authorize,inspect
from proposal_audit import sha,read,raw,require,pretty
def check(n):
    verify_package()
    suite=D/f'blind{cases[n[:-2]]}'
    path,=(R/n/'work/private/trial-requests').glob('*.json')
    public=C/('reviewer-'+n+'.json')
    require(raw(public)==raw(R/public.name),'reviewer')
    r=p.Review(path,public)
    authorize(r)
    require(r.gid==goals[n] and r.body['text'].encode()==raw(suite/'wish.txt') and r.mandate['authorVersion']==34,'scope')
    r.unsigned=True
    plan,_,out=r.trial(1,'')
    require(path.stem==plan['trial'] and len(r.calls)==1,'trial mismatch')
    print(n,r.gid,path.stem,list(out),[tuple(row) for row in r.money.execute('select status,charged,pending,conflict,dispatch_state from leases')])
    return path,out,suite
