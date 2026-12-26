#!/usr/bin/env python3
"""Regenerate paired summary. Reject missing, reordered, failed or inconsistent samples."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1] / "backend/performance/evidence/trees"
PROOF = {True: "3bd344ed29b586f6294d6446924285575309f4c53bf495e39d080fc96ca8c7f3",
         False: "af2f8594702c1f984827949d338497f5c8fea336e1e9f63350950ea8bebccf97"}
CASES = {
    "screen": (6, "prior fd range host review native walks python full"),
    "confirm": (20, "legacy prior walks"),
    "chain": (12, "legacy prior walks formatted python full"),
    "shared": (10, "prior walks formatted python full"),
    "phases": (6, "prior walks formatted full"),
    "writer": (6, "formatted full duo quad"),
    "resident": (6, "prior walks formatted full"),
}


def require(ok, where):
    if not ok:
        raise ValueError(f"invalid sample or incomplete series at {where}")


def read(folder, label):
    with (folder / (label + ".jsonl")).open() as stream:
        header = json.loads(next(stream))
        require(header["hardware"]["base"].startswith("0f057e55"), label)
        return header, [json.loads(s) for s in stream]


def groups(rows, modes, pairs, name):
    require(len(rows) == len(modes)*pairs, name)
    for i, row in enumerate(rows):
        k, pos = divmod(i, len(modes))
        pivot = k//2 % len(modes)
        order = modes[pivot:]+modes[:pivot]
        mode = order[::(-1 if k%2 else 1)][pos]
        require((row["pair"], row["pos"], row["mode"], row["accepted"]) == (k, pos, mode, 1)
                and "error" not in row and row["proof"] == rows[0]["proof"], (name, k, mode))
    return {m: [r for r in rows if r["mode"] == m] for m in modes}


def verify_flow(label, header, rows):
    n, modes = CASES[label]
    nested = label != "shared"
    require(header["nested"] == nested and header["phases"] == (label == "phases")
            and header.get("resident", False) == (label == "resident")
            and header.get("diagnose", False) == (label in ("writer", "resident"))
            and header["modes"] == modes.split() and header["pairs"] == n
            and header["reference"] == "03a555c866df2d79103f3ae130e3667b634f5ae6", label)
    by_mode = groups(rows, modes.split(), n, label)
    for r in rows:
        where = (label, r["pair"], r["mode"])
        native = r["mode"] in ("native", "formatted", "full", "duo", "quad")
        settled = 8 if nested else 2
        require(r["revision"] == "cr-79a74dc6d8364f151a2a" and r["proof"] == PROOF[nested]
                and r["status"] == "accepted" and len(r["calls"]) == 13
                and len(r.get("worker_close_ms", [])) == settled-2
                and r["settled"] == settled and r["spent"] == settled*120
                and not any(r[k] for k in ("pending", "extra_threads", "extra_fds", "fallbacks"))
                and r["native_count"] == 16*int(native) and r["syncs"] == 31
                and r["saves"] == 16 and r["events"] == 15
                and r["total_reads"] == r["reads"]+r["direct_reads"] == 3103
                and r["total_bytes"] == r["bytes"]+r["direct_bytes"] == 49548661, where)
        if r["mode"] != "legacy":
            require(r["files"] == 256 and r["source_bytes"] == 4194304*(1+(r["mode"] == "range")), where)
        r.update(r["stages_ms"])
        r["all_close"] = r["close"]+sum(r.get("worker_close_ms", []))
        r["work_excl_close"] = r["_run_plan"]-sum(r.get("worker_close_ms", []))
        for k, times in r.get("phases_ms", {}).items():
            r[k] = sum(times)
        if label == "phases":
            for name, count in (("stage_g.scan.tree_hashes", 3), ("miniswe_adapter.host_acceptance.candidate_revision", 2),
                                ("miniswe_adapter.host_acceptance.size_and_safety_gate", 1),
                                ("genorg.org_base._Store.save", 16)):
                require(len(r["phases_ms"][name]) == count, where)
        if header.get("diagnose"):
            require(r["writer"]["wchar"] == 8388608, where)
            r.update({"writer."+k: v for k, v in r["writer"].items()})
    return by_mode


def report(out, label, by_mode, refs):
    for mode, rows in by_mode.items():
        for k, v in rows[0].items():
            if not isinstance(v, (int, float)) or k in ("pair", "pos", "accepted", "size", "n"):
                continue
            values = [r[k] for r in rows]
            n = len(values)
            columns = [label, mode, n, 0, k, median(values), sorted(values)[math.ceil(n*.95)-1],
                       max(values), n*1000/sum(values) if k in ("ms", "cpu_ms", "with_audit_ms",
                                                               "process_ms", "resident_ms") else ""]
            for ref in refs:
                base = [r[k] for r in by_mode[ref] if k in r]
                if len(base) != n or min(values+base) <= 0 or not (k == "ms" or k.endswith("_ms") or k.startswith("_") or k == "all_close" or "." in k):
                    out.writerow(columns+[ref]+[""]*4)
                    continue
                ratios = [a/b for a, b in zip(base, values)]
                out.writerow(columns+[ref, median(ratios), min(ratios), max(ratios),
                                      sum(x > 1 for x in ratios)])


def small(folder, out, label):
    _, rows = read(folder, label)
    copies = label == "copy"
    modes = ["prior", "stream", "range"] if copies else ["prior", "native"]
    sizes = [16, 256, 1024, 8] if copies else [32, 256, 2000]
    require(len(rows) == len(modes)*len(sizes)*6, label)
    for size in sizes:
        name = f"{label}-{size}"
        selected = [r for r in rows if r["n"] == size]
        result = groups(selected, modes, 6, name)
        for r in selected:
            if copies:
                b = {16: 1024, 256: 16384, 1024: 4096, 8: 2097152}[size]
                require(r["size"] == b and r["files_checked"] == size*2 and r["destination_bytes"] == b*size*2
                        and r["logical_source_bytes"] == b*size*(1+(r["mode"] == "range")), name)
            else:
                require(r["syncs"] == 31 and r["saves"] == 16 and r["state_bytes"] == selected[0]["size"], name)
            r.update(r["io"])
        report(out, name, result, ["prior"])


def main(folder):
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow("series mode n errors metric p50 p95 max accepted_per_second ref paired_p50 min_ratio max_ratio wins".split())
    for name in CASES:
        by_mode = verify_flow(name, *read(folder, name))
        refs = {"confirm": ["legacy", "prior"], "chain": ["legacy", "prior", "walks", "python"],
                "writer": ["formatted", "full"], "shared": ["prior", "walks", "python"]}.get(name, ["prior"])
        report(out, name, by_mode, refs)
    _, rows = read(folder, "layout")
    by_mode = groups(rows, ["flat", "shard"], 6, "layout")
    for r in rows:
        require(r["files_checked"] == 512 and r["counts"]["create"] == 512
                and r["io"]["wchar"] == 8388608, "layout")
        r.update({k+"_ms": v for k, v in r["spans_ms"].items()})
        r.update(r["io"])
    report(out, "layout", by_mode, ["flat"])
    for name in ("copy", "state"):
        small(folder, out, name)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT)
