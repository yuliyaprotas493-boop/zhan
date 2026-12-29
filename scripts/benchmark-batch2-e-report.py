#!/usr/bin/env python3
"""Recompute the evidence tables. Fail closed on missing pairs or divergent outputs."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import statistics

DEFAULT = Path(__file__).resolve().parents[1] / "backend/performance/evidence"


def read(folder, name):
    return [r for r in map(json.loads, (folder / f"{name}.jsonl").read_text().splitlines())
            if "hardware" not in r]


def median(rows, key):
    if key not in rows[0]:
        return ""
    return round(statistics.median(r[key] for r in rows), 4)


def summarize(name, records, count):
    groups = defaultdict(lambda: defaultdict(dict))
    for r in records:
        key = (r.get("files", 256), r.get("rounds", 6), r.get("dirty", 1))
        by_pair = groups[key][r["mode"]]
        if r["pair"] in by_pair:
            raise ValueError("duplicate sample")
        by_pair[r["pair"]] = r
    for (n, rounds, dirty), modes in groups.items():
        reference = {"diff": "python", "delta": "journal", "reuse": "prior"}.get(name, "full")
        if name.startswith("flow"):
            required = {"full", "batch1", "scandir"}
        elif name == "delta":
            required = {"journal", "delta"}
        elif name == "reuse":
            required = {"prior", "scandir"}
        elif name == "diff":
            required = {"python", "launch", "resident", "batch", "ack"}
        else:
            required = {"full", "batch1", "scandir", "journal"}
        if set(modes) != required:
            raise ValueError(f"{name} mode missing")
        traces = set()
        for mode, pairs in modes.items():
            if set(pairs) != set(range(count)):
                raise ValueError(f"{name} unpaired {n} {mode}")
            rows = list(pairs.values())
            for r in rows:
                if "error" in r or (mode != "ack" and r["accepted"] < 1):
                    raise ValueError(f"{name} failed, inspect {r}")
                traces.add(r.get("trace", r.get("revision")))
            if len(traces) != 1:
                raise ValueError(f"{name} different outputs")
            latencies = sorted(r["ms"] for r in rows)
            ratios = [modes[reference][i]["ms"]/r["ms"] for i, r in pairs.items()]
            row = dict(suite=name, files=n, rounds=rounds, dirty=dirty, mode=mode,
                       n=count, accepted=sum(r["accepted"] for r in rows), errors=0,
                       p50_ms=median(rows, "ms"), p95_ms=round(latencies[math.ceil(.95*count)-1], 4),
                       max_ms=round(latencies[-1], 4), cpu_ms=median(rows, "cpu_ms"),
                       peak_kib=max(r["rss_kib"] for r in rows), reference=reference,
                       ratio_min=round(min(ratios), 4), ratio_p50=round(statistics.median(ratios), 4),
                       ratio_max=round(max(ratios), 4))
            if mode == "ack":
                for k in ("ratio_min", "ratio_p50", "ratio_max", "reference"):
                    row[k] = ""
            for field in ("reads", "bytes", "stats", "dirs", "disk_bytes", "initial_ms", "verify_ms",
                          "writes_ms", "checkpoints_ms", "process_ms", "artifacts", "scan_ms",
                          "tx", "rx", "encode_ms", "kernel_ms"):
                row[field] = median(rows, field)
            row["fallback_scans"] = sum(r["fallback_scans"] for r in rows) if "fallback_scans" in rows[0] else ""
            for field in ("before_us", "after_us"):
                row[field] = median([r[field] for r in rows], "p50") if rows[0].get(field) else ""
            yield row


def queue(records):
    groups = defaultdict(list)
    for r in records:
        if r.get("error") or r["remaining"]:
            raise ValueError(r)
        for phase in r["phases"]:
            if phase["accepted"] != r["jobs"] or phase["errors"]:
                raise ValueError(phase)
            groups[r["kind"], r["slots"], phase["phase"]].append(
                dict(phase, idle=r["idle_cpu_100ms"], close=r["shutdown_ms"], pair=r["pair"]))
    if len(groups) != 36:
        raise ValueError("incomplete queue grid")
    for (kind, slots, phase), rows in groups.items():
        if len(rows) != 5 or {r["pair"] for r in rows} != set(range(5)):
            raise ValueError("unpaired queue trial")
        rate = median(rows, "per_second")
        base = median(groups[kind, 16, phase], "per_second")
        yield dict(kind=kind, slots=slots, phase=phase, n=len(rows), accepted=sum(r["accepted"] for r in rows),
                   errors=0, per_second=rate, vs16=round(rate/base, 3),
                   low=round(min(r["per_second"] for r in rows), 3),
                   high=round(max(r["per_second"] for r in rows), 3),
                   cpu_ms=median(rows, "cpu_ms"), peak_kib=max(r["rss_kib"] for r in rows),
                   active_max=max(r["active_peak"] for r in rows),
                   p50_ms=median([r["latency"] for r in rows], "p50"),
                   p95_ms=median([r["latency"] for r in rows], "p95"),
                   max_ms=max(r["latency"]["max"] for r in rows),
                   queue_p95_ms=median([r["queue"] for r in rows], "p95"),
                   service_p95_ms=median([r["service"] for r in rows], "p95"),
                   idle_cpu_100ms=median(rows, "idle"), shutdown_ms=median(rows, "close"))


def save(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("directory", nargs="?", type=Path, default=DEFAULT)
    folder = p.parse_args().directory
    rows = []
    for name, groups in [("matrix", 18), ("clean", 1), ("exact", 1), ("capture", 2), ("large", 3),
                         ("delta", 2), ("reuse", 2), ("flow", 1), ("flow-timed", 1), ("diff", 3),
                         ("final", 1), ("flow-final", 1)]:
        result = list(summarize(name, read(folder, name), 3 if name == "large" else 5))
        if len({(r["files"], r["rounds"], r["dirty"]) for r in result}) != groups:
            raise ValueError("missing workload")
        rows.extend(result)
    save(folder/"summary.csv", rows)
    save(folder/"queue.csv", list(queue(read(folder, "queue"))))
    print("Verified", sum(r["n"] for r in rows), "samples, excluding pilots, and 90 two-phase queue runs.")


if __name__ == "__main__":
    main()
