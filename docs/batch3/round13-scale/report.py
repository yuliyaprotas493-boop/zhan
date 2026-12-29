"""Recompute the published measurements offline. Python standard library only."""
import argparse
import csv
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from run import FILE_BYTES, SIZES, VERSION, sample


def peak(intervals):
    events = [(t,delta) for a,b in intervals if a < b for t,delta in ((a,1),(b,-1))]
    current = best = 0
    for _,delta in sorted(events):  # Half-open. End before starting at the same timestamp.
        current += delta
        best = max(current,best)
    return best


def bounds(project):
    # Linux Instant and Python monotonic_ns use CLOCK_MONOTONIC. A Rust builtin
    # occupies at least d ns somewhere inside [a,b). Its exact position is unknown.
    windows = [(r[4],r[5],r[6]*1000) for r in project["rows"]]
    assert all(project["submitNs"] <= a < b <= project["endNs"] and 0 < d <= b-a for a,b,d in windows)
    upper = peak((a,b) for a,b,_ in windows)
    lower = max(1, peak((b-d,a+d) for a,b,d in windows))
    # If every placement spends > k * length in any sub-window, at least k+1
    # builtins must have overlapped, even when forced intersections are empty.
    for left,_,_ in windows:
        for _,right,_ in windows:
            if left < right:
                span = right-left
                work = sum(max(0,d-max(0,left-a)-max(0,b-right)) for a,b,d in windows)
                lower = max(lower, (work+span-1)//span)
    assert lower <= upper
    return lower,upper


@lru_cache(None)
def expected(number):
    return sha256(sample(number)).hexdigest()


def validate(data):
    seen = set()
    assert [(p["size"],p["offset"]) for p in data] == [(n,i) for n in SIZES for i in range(0,n,64)]
    assert len({p["goal"] for p in data}) == len(data)
    for p in data:
        count = min(64,p["size"])
        assert p["planned"] == count+1 and p["pending"] == p["requests"] == len(p["rows"]) == count
        assert p["status"] == "awaiting_review"
        assert all(p[k] == 0 for k in ("signatures","accepted","deliveries","modelCalls"))
        assert p["ledger"] == dict(spent=0,prompt=0,completion=0,unknown_usage=0,settled=count,charged_leases=0)
        assert len(p["cpuUs"]) == 4 and p["samples"] > 0
        assert all(0 <= p[k][0] <= p["endNs"] for k in ("processPeak","rssPeak"))
        for i,(n,st,member,iid,a,b,d,value,receipt) in enumerate(p["rows"],1):
            assert i == n and iid not in seen and st != p["indexStation"]
            assert st.startswith("st-"+p["goal"]+"-") and member.startswith("mem_local_inventory_")
            assert re.fullmatch(r"[a-f0-9]{64}", receipt) and value == expected(n+p["offset"])
            seen.add(iid)


def quantile(values, percent):
    return sorted(values)[(len(values)*percent-1)//100]


def summary(projects):
    rows = [r for p in projects for r in p["rows"]]
    intervals = [bounds(p) for p in projects]
    total = sum(p["endNs"] for p in projects)
    first = min(r[5] for r in projects[0]["rows"])
    # Cumulative active time across serial projects. No data generation or teardown.
    arrivals,elapsed = [],0
    for p in projects:
        arrivals.extend(elapsed+r[5] for r in p["rows"])
        elapsed += p["endNs"]
    def seconds(ns):
        return round(ns/1e9,6)
    return dict(files=len(rows), projects=len(projects), planned=sum(p["planned"] for p in projects),
                indexesSkipped=len(projects), stationsUsed=len({r[1] for r in rows}),
                stationsPlanned=len({r[1] for r in rows} | {p["indexStation"] for p in projects}),
                maxMembersPerProject=max(len({r[2] for r in p["rows"]}) for p in projects),
                minRustPeak=max(a for a,b in intervals), maxRustPeak=max(b for a,b in intervals),
                firstS=seconds(first), submitFirstS=seconds(first-projects[0]["submitNs"]),
                reviewS=seconds(total), submitReviewS=seconds(total-sum(p["submitNs"] for p in projects)),
                receiptP50S=seconds(quantile(arrivals,50)), receiptP95S=seconds(quantile(arrivals,95)),
                builtinP50Ms=quantile([r[6] for r in rows],50)/1000,
                builtinP95Ms=quantile([r[6] for r in rows],95)/1000,
                fileRate=round(len(rows)*1e9/total,3),
                cpuS=sum(sum(p["cpuUs"]) for p in projects)/1e6,
                samplePeakMiB=round(max(p["rssPeak"][1] for p in projects)/2**20,2),
                sampleMaxProcesses=max(p["processPeak"][2] for p in projects),
                settled=sum(p["ledger"]["settled"] for p in projects),
                pending=sum(p["pending"] for p in projects), calls=sum(p["modelCalls"] for p in projects),
                spent=sum(p["ledger"]["spent"] for p in projects), deliveries=sum(p["deliveries"] for p in projects))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser()
    parser.add_argument("raw", type=Path)
    parser.add_argument("--projects", action="store_true")
    args = parser.parse_args()
    env,*records = map(json.loads, args.raw.read_text().splitlines())
    assert env["version"] == VERSION and env["bytesPerFile"] == FILE_BYTES
    validate(records)
    if args.projects:
        output = [dict(size=p["size"],offset=p["offset"],**summary([p])) for p in records]
    else:
        output = [summary([p for p in records if p["size"] == n]) for n in SIZES]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(output[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(output)
