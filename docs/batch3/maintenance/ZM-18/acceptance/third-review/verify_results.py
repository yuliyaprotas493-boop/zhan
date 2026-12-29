"""Verify the released counts, evidence provenance and the five unchanged test scripts."""
from pathlib import Path
from hashlib import sha256
import json,re
if not __debug__: raise SystemExit("Run with assertions enabled")
root=Path(__file__).resolve().parent
meta=json.loads((root/"package.json").read_bytes())
assert meta["revision"]=="8482c704698219042329dd337c3b5e36fdddce52"
assert meta["manifest_sha256"]=="f4cdf1df1b33ac7c798dc35d779f34a3f906ec1a3e13f0f80b8dc422ee043cf8"
assert meta["zip_sha256"]=="896e655841ef41de437140130d4e70ae4307947ff265dd7fa3b5474e68ed9401"
assert meta["zip_and_installation_files"]==259 and len(meta["git_sources"])==16
known={
    "orders":"7e3f0e190919486a2b58835a9def6cf27f77732c43dd750fbe40ef74b2934bed",
    "scope":"ede851c7c0373ee8fb9537dffde94f077bca894467db54530157332c2dbe7e88",
    "legacy":"1e5e1680dea8e45cdf9b8eb16ff0011ab13deac6fe197c4e739d2c1c6c82318b",
    "recovery":"d80261a14ecda660c7c887459309cf80d372fd7892d00c1fdf5b67b9d318792a",
    "final_read":"8d5cb721ca10a8f8587a45f2873a6f898215cf5fcee844ec45ef04dd7b4c3cd4"}
for name,digest in known.items():
    assert sha256((root/("check_"+name+".py")).read_bytes()).hexdigest()==digest

def rows(name):
    raw=(root/(name+".jsonl")).read_text()
    assert not re.search(r"(?:/tmp/|/workspace|Bearer |g-[a-f0-9]{10}|d-[a-f0-9]{24}|public_key|secret)",raw)
    header,*items=map(json.loads,raw.splitlines())
    assert header==dict(revision=meta["revision"],mode="linux-project-v1",manifestSha256=meta["manifest_sha256"],files=259)
    return items

def ledger(n,pending=0,retries=0):
    return dict(requests=n,development_orders=n,development_pending=pending,development_retries=retries)

orders=rows("orders")
last=rows("final-read")
tail=rows("tail")
assert [r["case"] for r in orders]==["withdraw-reference","withdraw-source","stop-review","stop-edit","control"]
assert [r["case"] for r in last]==["during-final-read-"+n for n in ("discussion","term","reviewer")]
assert [r["case"] for r in tail]==["tail-"+n for n in ("discussion","term","control")]
for r in orders+last+tail:
    n=int(r["case"] in ("control","tail-control"))
    assert r["ledger"]==ledger(n) and r["remaining"]==2-n and r["preview_counts"]==[1,0]
    assert r["unavailable"] is (not n) and r.get("focus",False) is bool(n)
for r in orders[:-1]+last:
    assert r["staged"]==1
assert all(r["triggered"] and r["submit"]!="completed" for r in last)
for i,r in enumerate(tail):
    assert r["trace"]==["staged","reference-read","initial-term","settings-start","settings-read",
        ("source-denied","new-term","same-term")[i]]
    assert r["record"]==r["folders"]==r["pointers"]==int(i==2)
scope,=rows("scope")
assert scope["registrations"]==2 and scope["published_projects"]==scope["orders"]==0
assert len(scope["allowed"])==6 and len(scope["denied"])==scope["count"]==65
assert {"other-local-both-confirm","same-hits-untouched","same-hits-edited","late-pause","no-preview"}<=scope["denied"].keys()
legacy,=rows("legacy")
assert legacy["ledger"]==ledger(1) and legacy["remaining"]==1 and legacy["local_programs"]==0
assert legacy["source_link_same_goal"] and not legacy["receipt_authorized"]
recovery=rows("recovery")
assert [r["case"] for r in recovery]==["same-person-new-term","discussion-revoked","seal-unavailable",
                                     "post-commit-interruption","reopened"]
assert all(r["ledger"]==ledger(0) and r["remaining"]==2 for r in recovery[:3])
a,b=recovery[-2:]
assert a["ledger"]==a["after_commit"]==ledger(1,1) and a["blocked"]==1 and a["links"]==0
assert b["ledger"]==ledger(1) and b["remaining"]==a["remaining"]==1
assert b["same_goal"] and b["links"]==1 and not b["blocked"]
direct,=rows("direct")
assert direct["term_changed"] and direct["opened_empty"] and direct["rollback"]==ledger(0)
assert direct["unlinked_content_record"]==1 and direct["refused"]=="Refusal"
assert direct["duplicate_same_goal"] and direct["no_topic_transferred"]
assert direct["ledger"]==ledger(1,retries=1) and direct["remaining"]==1
print("Verified 5 unchanged scripts, 7 evidence files, transaction counts, recovery and direct entry.")
