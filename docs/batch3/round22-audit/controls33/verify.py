"""Narrow adaptation of the previous provenance checks to public controls #12–14."""
from pathlib import Path
import os,sys,subprocess,shutil,zipfile,json,types
C=Path(__file__).resolve().parent
D=C.parent
R=Path('/opt/zhan-history/site-09')
T=Path('/tmp/accept33')
K=R/'zhan-v9-4e7ce06/zhan-local'
sys.path[:0]=[str(D),str(K/'backend')]
cases={'fold':12,'show':13,'ctrl':14}
goals=dict(zip(['fold33','show33','ctrl33','fold34','show34','ctrl34'],['g-9f760dc12c','g-161efef27a','g-89bfb0c688','g-08cf67d7c7','g-19b664e809','g-d36f493ef6']))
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
s=changed(s,'TemporaryDirectory(dir=HERE)','TemporaryDirectory(dir=T)')
s=changed(s,'        verdict = read(loc/', '''        if self.unsigned:
            require(not (loc/(h+".decision")).exists(), "already decided")
            return dict(**plan,trial=h), None, outputs
        verdict = read(loc/''')
s=changed(s,'raw(HERE / ("trial-"','raw(C / ("trial-"')
s=changed(s,'elif self.mandate["authorVersion"]==32:', 'elif self.mandate["authorVersion"]==33:')
s=changed(s,'script,marker=cases[job]', '''suite="blind"+str(public[job[:-2]])
                script,marker=cases[suite]''')
s=changed(s,'self.trust==read(HERE/("reviewer-"+job+".json"))\n                        and raw(HERE/job/', 'self.trust==read(C/("reviewer-"+job+".json"))\n                        and raw(HERE/suite/')
s=changed(s,'sha(raw(HERE/job/"check.py"))','sha(raw(HERE/suite/"check.py"))')
p.__dict__.update(C=C,T=T,goals=goals,public=cases)
exec(compile(s,p.__file__,'exec'),p.__dict__)
p.Review.unsigned=False
from delivery_audit import authorize,inspect
from proposal_audit import sha,read,raw,require,pretty
def check(n):
    suite=D/f'blind{cases[n[:-2]]}'
    path,=(R/n/'work/private/trial-requests').glob('*.json')
    public=C/('reviewer-'+n+'.json')
    require(raw(public)==raw(R/public.name),'reviewer')
    r=p.Review(path,public)
    authorize(r)
    require(r.gid==goals[n] and r.body['text'].encode()==raw(suite/'wish.txt') and r.mandate['authorVersion']==33,'scope')
    r.unsigned=True
    plan,_,out=r.trial(1,'')
    require(path.stem==plan['trial'] and len(r.calls)==1,'trial mismatch')
    print(n,r.gid,path.stem,list(out),[tuple(row) for row in r.money.execute('select status,charged,pending,conflict,dispatch_state from leases')])
    return path,out,suite
if __name__=='__main__':
    for n in sys.argv[1:]:
        shutil.copyfile(R/('reviewer-'+n+'.json'),C/('reviewer-'+n+'.json'))
        check(n)
