#!/usr/bin/env python3
"""Validate all recorded pairs before computing any comparisons. Print CSV."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

REFERENCE = "7fbd03539578426be64846111267f2edd4855337"
PHASES = ("snapshot", "reserve", "settle")


def require(condition, label):
    if not condition:
        raise ValueError(label)


def read(folder, name):
    records = [json.loads(line) for line in (folder / f"{name}.jsonl").read_text().splitlines()]
    header, rows = records[0], records[1:]
    require("hardware" in header and rows, name)
    for r in rows:
        require(not r.get("error") and r.get("accepted") == 1 and not r.get("extra_fds")
                and not r.get("extra_threads"), f"{name}: failed pair {r.get('pair')}, see raw data")
    return header, rows


def paired(rows, n, modes):
    keys = {(i, mode) for i in range(n) for mode in modes}
    positions = {(i, p) for i in range(n) for p in range(len(modes))}
    require(len(rows) == len(keys) and {(r["pair"], r["mode"]) for r in rows} == keys, "incomplete pair")
    require({(r["pair"], r["pos"]) for r in rows} == positions, "missing position")
    require(len({r["proof"] for r in rows}) == 1, "different outputs")
    return {mode: sorted([r for r in rows if r["mode"] == mode], key=lambda r: r["pair"]) for mode in modes}


def emit(name, mode, metric, data):
    data = sorted(data)
    measures = [data[0], median(data), data[math.ceil(.95*len(data))-1], data[-1]]
    report.append([name, mode, metric, len(data), *(round(v, 6) for v in measures)])


def compare(name, groups, ref, fields, ratios):
    for mode, samples in groups.items():
        for k in fields:
            emit(name, mode, k, [r[k] for r in samples])
        for k in ratios:
            if mode != ref:
                values = [a[k]/b[k] for a, b in zip(groups[ref], samples)]
                emit(name, mode, ref+"_over_"+k, values)
                emit(name, mode, ref+"_over_"+k+"_win_rate", [sum(x > 1 for x in values)/len(values)])


def chain(folder, name, n, modes, nested=True):
    header, rows = read(folder, name)
    require(header["reference"] == REFERENCE and header["nested"] == nested and header["pairs"] == n
            and header["modes"] == modes and header["phases"] == (name == "phases"), name)
    count = 8 if nested else 2
    # Frozen from the prior independent six-seat fixtures, before this experiment.
    proof = ("3bd344ed29b586f6294d6446924285575309f4c53bf495e39d080fc96ca8c7f3" if nested else
             "af2f8594702c1f984827949d338497f5c8fea336e1e9f63350950ea8bebccf97")
    require(all(r["proof"] == proof for r in rows), name + ": wrong reference proof")
    fields = ["ms", "with_audit_ms", "process_ms", "cpu_ms", "copy_ms", "store_ms", "scan_ms", "audit_ms",
              "connections", "cache_hits", "syncs", "saves", "stats", "dirs", "bytes", "reads", "disk_bytes",
              "rss_kib", "db_bytes", "all_close_ms", "plan_ex_worker_close_ms", "acceptance_ms", "review_ms",
              "finish_ms", "unaccounted_ms"]
    for r in rows:
        require(r["revision"] == "cr-79a74dc6d8364f151a2a" and r["status"] == "accepted"
                and r["saves"] == 16 and r["syncs"] == 31 and r["settled"] == count and not r["pending"]
                and r["spent"] == count*120 and len(r["calls"]) == 13
                and len(r.get("worker_close_ms", [])) == count-2, f"{name}: output contract")
        if r["mode"] in ("pair", "plain", "both", "all"):
            require(r["files"] == 256 and r["source_bytes"] == 4194304, "unexpected input copy")
        stages = r["stages_ms"]
        work = sum(r.get("worker_close_ms", []))
        r["all_close_ms"] = stages["close"] + work
        r["plan_ex_worker_close_ms"] = stages["_run_plan"] - work
        r["unaccounted_ms"] = r["ms"]-sum(stages.values())-r["copy_ms"]
        for key in ("acceptance", "review", "finish"):
            r[key+"_ms"] = stages["_"+key]
        if name == "phases":
            for key in PHASES:
                spans = r["phases_ms"]["miniswe_adapter.budget_ledger.BudgetLedger."+key]
                require(len(spans) == (58-r["cache_hits"] if key == "snapshot" else 14), key)
                r[key+"_ms"], r[key+"_count"] = sum(spans), len(spans)
    if name == "phases":
        fields.extend(k+suffix for k in PHASES for suffix in ("_ms", "_count"))
    groups = paired(rows, n, modes)
    compare(name, groups, modes[0], fields, ["ms", "with_audit_ms", "cpu_ms", "process_ms", "copy_ms"])
    for mode, samples in groups.items():
        emit(name, mode, "accepted_per_run_wall_second", [1000*n/sum(r["ms"] for r in samples)])
        emit(name, mode, "accepted_per_cpu_second", [1000*n/sum(r["cpu_ms"] for r in samples)])
    if "both" in groups and "plain" in groups:
        compare(name, {m: groups[m] for m in ("plain", "both")}, "plain", [], ["ms"])
    if name == "chain":
        compare(name, {m: groups[m] for m in ("old", "plain", "both")}, "old", [], ["ms", "cpu_ms"])


def load(folder, name):
    _, records = read(folder, name)
    cases = {(r["kind"], r["n"], r["size"]) for r in records}
    require(len(cases) == (6 if name == "kernel" else 10), name)
    for case in sorted(cases):
        kind, count, size = case
        label = f"{name}-{kind}-{count}-{size}"
        items = [r for r in records if (r["kind"], r["n"], r["size"]) == case]
        fields = ["ms", "cpu_ms", "process_peak_kib", "rchar", "wchar", "read_bytes", "write_bytes"]
        for r in items:
            r.update(r["io"])
        if kind == "workspace":
            modes = ["old", "pair", "kernel"] if name == "kernel" else ["old", "pair"]
            fields.extend(["files_checked", "logical_source_bytes", "destination_bytes"])
            for r in items:
                require(r["files_checked"] == 2*count and r["destination_bytes"] == 2*count*size, label)
        else:
            modes = ["old", "session", "version"]
            fields.extend(["setup_ms", "close_ms", "cache_hits", "wal_before_close", "including_setup_ms"])
            for r in items:
                require(len(r["latency_ns"]) == r["queries"] == 128, label)
                require(r["commits"] == (0 if kind == "query" else 16), label)
                r["including_setup_ms"] = r["ms"]+r["setup_ms"]+r["close_ms"]
        groups = paired(items, 6, modes)
        compare(label, groups, "old", fields, ["ms", "cpu_ms"] +
                ([] if kind == "workspace" else ["including_setup_ms"]))
        if kind != "workspace":
            for mode, samples in groups.items():
                emit(label, mode, "one_snapshot_ns", [t for r in samples for t in r["latency_ns"]])


if __name__ == "__main__":
    report = []
    folder = (Path(sys.argv[1]) if sys.argv[1:] else
              Path(__file__).resolve().parents[1] / "backend/performance/evidence/io")
    chain(folder, "screen", 6, ["old", "pair", "session", "version", "encode", "plain", "both", "all"])
    chain(folder, "nested", 12, ["old", "session", "plain", "both"])
    chain(folder, "shared", 10, ["old", "plain", "both"], nested=False)
    chain(folder, "phases", 6, ["old", "plain", "both"])
    chain(folder, "chain", 8, ["legacy", "old", "plain", "both"])
    load(folder, "load")
    load(folder, "kernel")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["experiment", "mode", "metric", "n", "min", "p50", "p95", "max"])
    writer.writerows(report)
