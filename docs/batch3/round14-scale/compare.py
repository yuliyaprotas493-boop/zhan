"""Recompute 496 nested Rust spans and compare identical inputs across both runs."""
import argparse
import csv
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "round13-scale"
sys.path.insert(0, str(OLD))
import report as frozen


def number(value):
    assert type(value) is str and re.fullmatch("[0-9]+",value)
    return int(value)


def validate(records):
    frozen.validate(records)
    assert len({p["scope"] for p in records}) == 1
    previous = 0
    for p in records:
        assert re.fullmatch("[a-f0-9]{64}", p["scope"]) and p["clock"] == "CLOCK_MONOTONIC"
        origin = number(p["originNs"])
        assert previous <= origin
        previous = origin + p["endNs"]
        assert set(p["spans"]) == {r[3] for r in p["rows"]}
        pids = set()
        for _,_,_,iid,a,b,d,*_ in p["rows"]:
            pid,recv,start,end,finish,wall = p["spans"][iid]
            assert type(pid) is int and pid > 0 and pid not in pids
            pids.add(pid)
            assert type(wall) is int and wall > 0
            recv,start,end,finish = map(number,(recv,start,end,finish))
            assert origin+a <= recv <= start < end <= finish <= origin+b
            # The old counter includes RSS and truncates the full duration to us.
            assert end-start < (d+1)*1000


def coverage(spans):
    # Run a sweep over distinct time boundaries, integrating by active count.
    events = {}
    for a,b in spans:
        assert a < b
        events[a] = events.get(a,0) + 1
        events[b] = events.get(b,0) - 1
    histogram = {}
    active = previous = 0
    for t in sorted(events):
        if active:
            histogram[active] = histogram.get(active,0) + t-previous
        previous = t
        active += events[t]
    assert active == 0 and max(histogram) == frozen.peak(spans)
    assert sum(k*v for k,v in histogram.items()) == sum(b-a for a,b in spans)
    return histogram


def aggregate(new, old):
    stats = frozen.summary(new)
    before = frozen.summary(old)
    for key in ("files","projects","planned","indexesSkipped","settled","pending","deliveries"):
        assert stats[key] == before[key]
    spans = [(int(t[2]),int(t[3])) for p in new for t in p["spans"].values()]
    histogram = coverage(spans)
    union = sum(histogram.values())
    total = sum(p["endNs"] for p in new)
    assert 0 < union <= total
    durations = [b-a for a,b in spans]
    stats["outerMin"] = stats.pop("minRustPeak")
    stats["outerMax"] = stats.pop("maxRustPeak")
    return dict(**stats, oldReviewS=before["reviewS"],
                differenceS=round((total-sum(p["endNs"] for p in old))/1e9,6),
                measuredPeak=max(histogram), unionNs=union, sumNs=sum(durations),
                atLeastTwoNs=union-histogram.get(1,0), atPeakNs=histogram[max(histogram)],
                coveredPercent=round(union*100/total,3),
                innerP50Ms=frozen.quantile(durations,50)/1e6, innerP95Ms=frozen.quantile(durations,95)/1e6)


def compare(raw, mode):
    machine,*new = map(json.loads, raw.read_text().splitlines())
    baseline,*old = map(json.loads, (OLD/"raw.jsonl").read_text().splitlines())
    assert machine["version"] == "3218c9dcc93fc50723034797573a5d7cb3512d4c"
    assert baseline["version"] == frozen.VERSION
    assert machine["bytesPerFile"] == baseline["bytesPerFile"] == frozen.FILE_BYTES
    frozen.validate(old)
    validate(new)
    for p,q in zip(new,old,strict=True):
        assert [r[-2] for r in p["rows"]] == [r[-2] for r in q["rows"]]
    if mode == "total":
        return [aggregate(new,old)]
    if mode == "projects":
        return [dict(size=p["size"],offset=p["offset"],**aggregate([p],[q])) for p,q in zip(new,old)]
    return [aggregate([p for p in new if p["size"] == n], [q for q in old if q["size"] == n])
            for n in frozen.SIZES]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser()
    parser.add_argument("raw", type=Path)
    parser.add_argument("--mode", choices=["total","projects","sizes"], default="sizes")
    args = parser.parse_args()
    output = compare(args.raw,args.mode)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(output[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(output)
