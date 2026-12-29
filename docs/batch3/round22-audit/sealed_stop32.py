"""Offline first-round stop, no execution method or signing authority."""
from delivery_audit import *
from stage_e.offline_inference import decode,request
from stage_e.local_author import propose
from proposal_audit import check_units
import sys,traceback
p,pub,wish=map(Path,sys.argv[1:4])
r=Review(p,pub)
authorize(r,historical=True)
assert r.gid==sys.argv[4] and r.mandate["authorVersion"]==32
assert r.body["text"].encode()==raw(wish)
assert read(r.folder/"requested-1.json")["mandate"]==digest(r.mandate)
assert len(r.files)==int(sys.argv[5]) and r.revision.startswith(sys.argv[6])
assert all(subprocess.check_output(["git","show",r.revision+":"+name],cwd=HERE)==data for name,data in r.files.items())
assert {str(v.relative_to(r.project)) for v in r.project.rglob("*") if v.is_file()}==set(r.files)
print("Authorized",r.gid,"source",r.source,"wish",sha(raw(wish)),"plan",digest(r.mandate))
print("Verified",len(r.files),"files",r.revision,"seats",len(r.mandate["team"]))
def replay(system,user,schema,limit):
    unit="proposal-1-"+str(len(r.calls)+1)
    print(unit,"options",[s for s in user.splitlines() if len(s)>1 and s[1]=="　"] or user.splitlines()[-4:])
    assert (r.folder/unit/"bound.json").is_file()
    data=decode(r.proposal_call(unit,request(system,user,schema,limit,engine=r.policy["engine"])))
    print(unit,data)
    return data
assert read(r.folder/"development-stop.json")==dict(reason="proposal")
try:
    propose(r.body["text"],{k:v.decode() for k,v in r.files.items()},replay,version=32,feedback="")
except ValueError as exc:
    print("Stopped",type(exc).__name__,str(exc)[:320])
    for x in traceback.extract_tb(exc.__traceback__):
        print(Path(x.filename).name,x.lineno,x.name)
else:
    raise AssertionError("missing stop")
check_units(1,len(r.calls),r.calls,r.folder.glob("proposal-1-*"))
bills=list(r.money.execute("SELECT pool,charged,status,dispatch_state,pending,conflict FROM leases WHERE goal_id=?",(r.gid,)))
assert len(history(r,r.scope)["participants"])==len(r.calls)==len(bills)
assert sorted(tuple(x) for x in bills)==sorted(("proposal",c["tokens"],"settled","settled",0,None) for c in r.calls)
assert not any((r.folder/x).exists() for x in ["proposal-1.json","trial-1.json","decision-1.json","approved-plan.json","meta.json","files","acceptance.json","verification-report.json"])
assert not any(list((r.pr/d).glob("*")) for d in ("review-requests","trial-requests"))
print("Settled",len(r.calls),"calls",sum(x["tokens"] for x in r.calls),"tokens, zero pending. No trial, review, file, approval or acceptance.")
