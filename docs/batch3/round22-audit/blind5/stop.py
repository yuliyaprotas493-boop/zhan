from delivery_audit import *
from stage_e.offline_inference import decode,request
from stage_e.local_author import propose
from proposal_audit import replay_result,check_units
import sys,traceback
r=Review(*map(Path,sys.argv[1:]));authorize(r,historical=True)
assert r.gid=="g-3caa14185d" and r.mandate['authorVersion']==19
assert r.body["text"].encode()==raw(HERE/"blind5/wish.txt")
assert sha(r.body["requestId"].encode())=="d0d7af8fde5653e11f6a301c57804b46f919cae582a3a8f13877c73c12fdc904"
assert len(r.files)==32 and all(data==subprocess.check_output(["git","show",BASE+":"+name],cwd=HERE)
                            for name,data in r.files.items())
assert {str(p.relative_to(r.project)) for p in r.project.rglob("*") if p.is_file()}==set(r.files)
print("All 32 original files preserved, source",r.source,"owner wish",sha(r.body["text"].encode()))
plan,decision,_=r.trial(1,"")
assert decision['decision']=='revise'
assert read(r.folder/"requested-2.json")["mandate"]==digest(r.mandate)
assert read(r.folder/"development-stop.json")=={"reason":"proposal"}
print("Recorded terminal status",read(r.folder/"development-stop.json"))
start=len(r.calls)
def replay(system,user,schema,limit):
 n=len(r.calls)-start+1
 ctrl=request(system,user,schema,limit,engine=r.policy["engine"])
 answer=decode(r.proposal_call(f"proposal-2-{n}",ctrl))
 print("Reply",answer)
 return answer
try:replay_result(propose,r.body["text"],{k:v.decode() for k,v in r.files.items()},replay,19,2,decision['reason'],r._verified_first)
except ValueError as e:
 print("Round 2 stopped",type(e).__name__,str(e)[:160])
 for f in traceback.extract_tb(e.__traceback__): print(Path(f.filename).name,f.lineno,f.name)
else:raise AssertionError("actual status diverged")
check_units(2,len(r.calls)-start,r.calls[start:],r.folder.glob("proposal-2-*"))
bills=list(r.money.execute("SELECT pool,charged,status,dispatch_state,pending,conflict FROM leases WHERE goal_id=?",(r.gid,)))
assert len(history(r,r.scope)["participants"])==len(r.calls)==len(bills)
assert sorted(tuple(x) for x in bills)==sorted(("proposal",c['tokens'],"settled","settled",0,None) for c in r.calls)
print(len(r.calls),"settled calls",sum(x['tokens'] for x in r.calls),"tokens",len(r.calls)-start,"new calls")
assert not any((r.folder/f).exists() for f in ['proposal-2.json','trial-2.json','decision-2.json','approved-plan.json','meta.json','files','acceptance.json','verification-report.json'])
assert not any((r.pr/"review-requests").glob("*"))
assert {p.name for p in (r.pr/"trial-requests").glob("*")}=={plan["trial"]+ext for ext in [".json",".decision"]}
print("Only the original signed return. No second proposal, trial, job execution, delivery request, file or acceptance.")
