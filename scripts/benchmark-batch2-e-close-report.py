#!/usr/bin/env python3
"""Summarize fixed paired experiments. Incomplete or failed experiments are never ranked."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys


def read(name):
    rows = [json.loads(line) for line in (path / (name + ".jsonl")).read_text().splitlines()]
    if "hardware" not in rows[0]:
        raise ValueError(f"{name}: missing header")
    for row in rows[1:]:
        if row.get("error") or row.get("accepted", 1) != 1 or row.get("extra_threads") or row.get("extra_fds"):
            raise ValueError(f"{name}: failure at {row.get('pair')} {row.get('mode')}, inspect raw data")
    return rows[1:]


def paired(rows, n, modes):
    keys = {(k, m) for k in range(n) for m in modes}
    if len(rows) != len(keys) or {(r["pair"], r["mode"]) for r in rows} != keys:
        raise ValueError("incomplete pairs or duplicate records")
    return {m: sorted([r for r in rows if r["mode"] == m], key=lambda r: r["pair"]) for m in modes}


def emit(source, mode, metric, values):
    data = sorted(values)
    stats = [min(data), median(data), data[math.ceil(.95*len(data))-1], max(data)]
    report.append([source, mode, metric, len(data), *(round(v, 6) for v in stats)])


def flow(name, n, modes, count):
    rows = read(name)
    if len({r["proof"] for r in rows}) != 1:
        raise ValueError("different proofs")
    for r in rows:
        if (r["revision"] != "cr-79a74dc6d8364f151a2a" or r["status"] != "accepted"
                or r["settled"] != count or r["spent"] != 120*count or r["pending"]
                or len(r["calls"]) != 13 or len(r.get("worker_close_ms", [])) != count-2):
            raise ValueError("incomplete output")
        stages = r["stages_ms"]
        r["other_ms"] = r["ms"]-sum(stages.values())
        r["worker_sum_ms"] = sum(r.get("worker_close_ms", []))
        r["all_close_ms"] = stages["close"]+r["worker_sum_ms"]
        r["close_share_pct"] = r["all_close_ms"]*100/r["ms"]
        r["plan_without_worker_close_ms"] = stages["_run_plan"]-r["worker_sum_ms"]
        r["shared_cycle_ms"] = stages["close"] + r["release_to_stop_ms"]
        r["wall_without_close_ms"] = r["ms"]-r["all_close_ms"]
        for key, value in stages.items():
            r[key.strip("_")+"_ms"] = value
    groups = paired(rows, n, modes)
    for mode, samples in groups.items():
        for key in ("ms", "process_ms", "cpu_ms", "rss_kib", "stats", "dirs", "reads", "bytes",
                    "disk_bytes", "with_audit_ms", "audit_ms", "scan_ms", "run_plan_ms", "acceptance_ms",
                    "review_ms", "finish_ms", "other_ms", "plan_without_worker_close_ms", "worker_sum_ms",
                    "release_to_stop_ms", "shared_cycle_ms", "close_ms", "all_close_ms", "close_share_pct",
                    "wall_without_close_ms"):
            emit(name, mode, key, [r[key] for r in samples])
        for key in ("ms", "process_ms", "with_audit_ms", "all_close_ms", "cpu_ms"):
            for ref in (["baseline", "wake"] if "baseline" in groups else ["wake"]):
                if ref != mode and (ref == "baseline" or mode == "walk"):
                    emit(name, mode, ref+"_over_"+key,
                         [a[key]/b[key] for a, b in zip(groups[ref], samples)])
        if name == "phases":
            for key in samples[0]["phases_ms"]:
                spans = [r["phases_ms"][key] for r in samples]
                emit(name, mode, key+".count", [len(x) for x in spans])
                emit(name, mode, key+".ms", [sum(x) for x in spans])


def lifecycle():
    rows = read("drain")
    for kind, n in [("idle", 5), ("known", 3), ("unknown", 3)]:
        groups = paired([r for r in rows if r["kind"] == kind], n, ("baseline", "poll", "wake"))
        for mode, samples in groups.items():
            if kind == "idle":
                metrics = ["cpu_ms", "ms", "setup_ms", "voluntary_switches", "service_ticks", "requests"]
            else:
                metrics = ["completion_ms", "requests", "spent_at_return", "active_at_return",
                           "pending_at_return", "settled_at_return", "spent", "pending"]
                for r in samples:
                    pending = r["reserved"] if kind == "unknown" else 0
                    if (r["pending"] != pending or r["spent"] != (pending or 13) or r["requests"] != 1
                            or (mode == "wake" and (r["active_at_return"] or r["settled_at_return"] != 1
                                or r["spent_at_return"] != r["spent"] or r["pending_at_return"] != pending))):
                        raise ValueError("drain mismatch")
            for k in ["close_ms", *metrics]:
                emit(kind, mode, k, [r[k] for r in samples])
    soak, = [r for r in rows if r["kind"] == "soak"]
    if (soak["points"][-1]["cycles"] != 512
            or len({(r["fds"], r["threads"]) for r in soak["points"]}) != 1):
        raise ValueError("incomplete soak or leak")


def copies():
    groups = paired(read("copy"), 12, ("serial", "parallel"))
    for mode, samples in groups.items():
        for k in ("ms", "cpu_ms", "disk_bytes", "rss_kib"):
            emit("copy", mode, k, [r[k] for r in samples])
        emit("copy", mode, "serial_over_ms", [a["ms"]/b["ms"] for a, b in zip(groups["serial"], samples)])


if __name__ == "__main__":
    report = []
    path = (Path(sys.argv[1]) if sys.argv[1:] else
            Path(__file__).resolve().parents[1] / "backend/performance/evidence/close")
    flow("flow", 12, ["baseline", "poll", "wake", "walk"], 2)
    flow("nested", 10, ["baseline", "wake", "walk"], 8)
    flow("phases", 6, ["wake", "walk"], 8)
    lifecycle()
    copies()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["experiment", "mode", "metric", "n", "min", "p50", "p95", "max"])
    writer.writerows(report)
