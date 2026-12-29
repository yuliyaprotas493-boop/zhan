import sys,traceback
from delivery_audit import *
from stage_e.offline_inference import decode, request
from stage_e.local_author import propose
r=Review(*map(Path,sys.argv[1:]))
authorize(r,historical=True)
assert r.gid=="g-350252edbc" and r.body["text"].encode()==raw(Path(__file__).parent/'wish.txt')
assert r.mandate['authorVersion']==20 and read(r.folder/'requested-1.json')["mandate"]==digest(r.mandate)
print("Mandate",digest(r.mandate),"baseline",r.source,"original",sha(r.body["text"].encode()))
print("Authorized project",r.project.name,"files",len(r.files),"seats",len(r.mandate['team']))
print("Stopped",read(r.folder/"development-stop.json"))
for name,data in r.files.items():
 assert data==subprocess.check_output(["git","show",BASE+":"+name],cwd=HERE)
h=history(r,r.scope)
print("History count",len(h["participants"]))
def replay(system,user,schema,limit):
 unit=f"proposal-1-{len(r.calls)+1}"
 req=request(system,user,schema,limit,engine=r.policy["engine"])
 decoded=decode(r.proposal_call(unit,req))
 print(unit,decoded)
 return decoded
try:
 propose(r.body["text"],{k:v.decode() for k,v in r.files.items()},replay,feedback="",version=20)
except ValueError as e:
 print("Replay stopped",type(e).__name__,str(e)[:120])
 for f in traceback.extract_tb(e.__traceback__):print(Path(f.filename).name,f.lineno,f.name)
else:raise AssertionError("local result divergence")
assert len(r.calls)==len(h['participants'])==2
assert not any((r.folder/x).exists() for x in ["proposal-1.json","trial-1.json","decision-1.json","meta.json","acceptance.json"])
print("No submitted proposal, trial, decision, delivery or acceptance")
print([tuple(x) for x in r.money.execute('SELECT pool,charged,status,dispatch_state,pending,conflict FROM leases WHERE goal_id=?',(r.gid,))])
assert {str(x.relative_to(r.project)) for x in r.project.rglob('*') if x.is_file()}==set(r.files)
assert len(r.files)==32 and not (r.folder/'files').exists()
for d in ('review-requests','trial-requests'):
 assert not list((r.pr/d).glob('*'))
print('No trial or delivery requests, original 32 blobs intact')
