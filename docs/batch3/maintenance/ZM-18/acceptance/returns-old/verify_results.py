"""Check the historical candidate's actual observations, including the retained artifacts."""
from pathlib import Path
from hashlib import sha256
import json,re

if not __debug__: raise SystemExit("Use python3 -IB without -O")
root=Path(__file__).resolve().parent
def digest(name): return sha256((root/name).read_bytes()).hexdigest()
assert digest("criteria.md")=="c9e57c6233fb94f845b5de35ccf1014e9bd1ea63ccad27d38201674bfbb49b70"
assert digest("direct.jsonl")=="27861887b2e2f7121fa2e38022a3af2a4b393ff541171e7997b3f5ff66b18f2d"
assert digest("check_return.py")=="104e1d4ae6d3267c0d29ca8fca53ac88862824875fef1b22ead8669cf0b64d67"
assert digest("check_first.py")=="681edab9a3021cd97e5ef033cbdd23cfb1d12380c2bba8491b7064c6f116c01a"
meta=json.loads((root/"package.json").read_bytes())
assert meta["revision"]=="8482c704698219042329dd337c3b5e36fdddce52"
assert meta["zip_sha256"]=="896e655841ef41de437140130d4e70ae4307947ff265dd7fa3b5474e68ed9401"
assert meta["manifest_sha256"]=="f4cdf1df1b33ac7c798dc35d779f34a3f906ec1a3e13f0f80b8dc422ee043cf8"
assert meta["zip_and_installation_files"]==259
def read(name):
    raw=(root/name).read_text()
    assert not re.search(r"(?:/tmp/|/workspace|Bearer |g-[a-f0-9]{10}|d-[a-f0-9]{24}|public_key|secret|signature|cookie|session)",raw)
    header,*results=map(json.loads,raw.splitlines())
    assert header==dict(files=259,revision=meta["revision"],manifestSha256=meta["manifest_sha256"],mode="linux-project-v1")
    return results
direct,=read("direct.jsonl")
assert direct["unlinked_content_record"]==1 and direct["term_changed"] and not any(direct["rollback"].values())
assert direct["duplicate_same_goal"] and direct["remaining"]==1
def state(n):
    return dict(requests=n,development_orders=n,development_returns=int(n==2),
                development_pending=0,development_retries=0,development_reuse=0)
def delivery(item):
    assert item["verdict"]=="PASS" and item["accepted"] is False
    assert all(item[k] is True for k in ("task","automatic","package","integrity","trial_copy_checked"))
    assert item["changed_files"]==2 and item["unchanged_files"]==1
    assert all(item["first_party_program_calls"][k]>=1 for k in ("engineer","reviewer"))
for initial in (True,False):
    entries=read("first.jsonl" if initial else "return.jsonl")
    index={row["step"]:row for row in entries}
    if initial:
        expected=["interrupted-direct","before-explicit-retry","explicit-retry","initial","after-direct","reopened","complete"]
        names={"mandate"}
        start=0
        assert index["interrupted-direct"]["goal_folders"]==0 and index["explicit-retry"]["new_goal"]
    else:
        expected=["confirmed","initial","interrupted","before-explicit-retry","explicit-retry","rework","after-rework","reopened","complete"]
        names={"mandate","owner-return"}
        start=1
        assert index["confirmed"]["liveDispatch"] is False and index["confirmed"]["matches"]==[2,1,0]
        assert index["interrupted"]["original_available"] and not index["interrupted"]["successor_folder"]
        assert index["interrupted"]["internal_links_checked"] and index["explicit-retry"]["fresh_successor"]
        assert index["complete"]["return_recorded"]==1
        delivery(index["rework"])
    assert [row["step"] for row in entries]==expected
    assert all(row.get("accepted",False) is False for row in entries)
    event=index["interrupted-direct" if initial else "interrupted"]
    assert event["status"]==409 and event["staged"]==state(start+1)
    assert event["after"]==state(start) and event["remaining"]==2-start
    assert event["changed_preexisting"]==0 and event["new_objects"]==len(names)
    assert index["before-explicit-retry"]["ledger"]==state(start)
    assert index["before-explicit-retry"]["remaining"]==2-start
    assert index["explicit-retry"]["status"]==200
    delivery(index["initial"])
    for step in ("after-direct" if initial else "after-rework","reopened"):
        assert index[step]["ledger"]==state(start+1) and index[step]["remaining"]==1-start
    assert len([row for row in entries if "related" in row])==4
    for row in entries:
        if "related" not in row: continue
        assert set(row["related"])==names
        assert all(d==dict(file=1,registry=0,pending_or_request=0,pointers=0) for d in row["related"].values())
    final=index["complete"]
    assert final["distinct_deliveries"]==start+1 and final["same_project"] and final["package_intact"]
    assert final["liveDispatch"] is False and final["model_budget"]==0
print("Historical evidence matches the old candidate. Three real deliveries, no acceptance.")
print("Known failures reproduced. Unlinked files after first submission = 1 and after rework = 2.")
