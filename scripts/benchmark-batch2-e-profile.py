#!/usr/bin/env python3
"""Attribution runs separate from throughput. cProfile self-times and isolated probes."""
import cProfile
import hashlib
import json
import os
from pathlib import Path
import pstats
import sys
import tempfile
import time
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import CandidateScans, clock, frozen, hardware, summary


def stages(cls, controlled, root, files):
    profile = cProfile.Profile()
    for path in files:
        path.write_bytes(b"0"*16384)
    scan = cls(root, controlled=controlled)
    scans = []
    profile.enable()
    for k in range(128):
        scans.append(scan.snapshot())
        files[k].write_bytes(bytes([k+1])*16384)
        scans.append(scan.snapshot())
    scans.append(scan.verify())
    profile.disable()
    if scans[-1] != scans[-2]:
        raise ValueError("profile mismatch")
    stats = pstats.Stats(profile)
    rows = []
    for (filename, line, function), (_, n, self_s, cumulative, _) in stats.stats.items():
        rows.append([Path(filename).name, line, function, n, round(self_s*1000, 4),
                     round(cumulative*1000, 4)])
    return dict(total_ms=stats.total_tt*1000, functions=sorted(rows, key=lambda r: -r[4]))


def probes(root, paths):
    bodies = [p.read_bytes() for p in paths]
    names = [p.name for p in paths]
    manifest = {p.name: hashlib.sha256(b).hexdigest() for p, b in zip(paths, bodies)}
    encoded = json.dumps(manifest)
    stamps = [p.lstat() for p in paths]
    with os.scandir(root) as entries:
        unsorted = list(entries)
    return {
        "list": lambda: os.listdir(root),
        "scandir": lambda: list(os.scandir(root)),
        "sort_entries": lambda: sorted(unsorted, key=lambda e: e.name),
        "rglob": lambda: list(root.rglob("*")),
        "sort_paths": lambda: sorted(list(root.rglob("*"))),
        "path_objects": lambda: [root / n for n in names],
        "relative_parts": lambda: [p.relative_to(root).parts for p in paths],
        "stat": lambda: [os.stat(p, follow_symlinks=False) for p in paths],
        "stat_strings": lambda: [os.stat(str(p), follow_symlinks=False) for p in paths],
        "stamps": lambda: [CandidateScans.stamp(s) for s in stamps],
        "read": lambda: [p.read_bytes() for p in paths],
        "digest": lambda: [hashlib.sha256(b).hexdigest() for b in bodies],
        "copy": lambda: manifest.copy(),
        "encode": lambda: json.dumps(manifest),
        "decode": lambda: json.loads(encoded),
    }


def main():
    original = frozen()
    print(json.dumps({"hardware": hardware()}), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths = sorted(root / str(i) for i in range(256))
        for mode, cls in [("full", original), ("batch1", original), ("scandir", CandidateScans)]:
            print(json.dumps(dict(mode=mode, **stages(cls, mode != "full", root, paths))), flush=True)
        for name, run in probes(root, paths).items():
            run()
            wall, cpu = [], []
            for _ in range(31):
                c, t = time.process_time_ns(), clock()
                run()
                wall.append((clock()-t)/1e6)
                cpu.append((time.process_time_ns()-c)/1e6)
            tracemalloc.start()
            result = run()
            _, peak = tracemalloc.get_traced_memory()
            blocks = sum(s.count for s in tracemalloc.take_snapshot().statistics("filename"))
            tracemalloc.stop()
            del result
            print(json.dumps(dict(probe=name, wall_ms=wall, cpu_ms=cpu, summary=summary(wall),
                                  peak_alloc=peak, live_blocks=blocks)), flush=True)


if __name__ == "__main__":
    main()
