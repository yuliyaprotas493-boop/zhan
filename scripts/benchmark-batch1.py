"""Offline paired benchmark. Counts bytes read by the actual hash functions, including final verification."""
import argparse
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from stage_g.scan import CandidateScans


def sample(root, rounds, dirty, size, controlled):
    read = Path.read_bytes
    calls = size_read = 0

    def counted(path):
        nonlocal calls, size_read
        payload = read(path)
        calls += 1
        size_read += len(payload)
        return payload

    files = sorted(root.iterdir())
    for f in files:
        f.write_bytes(b"0" * size)
    snapshots = []
    scans = CandidateScans(root, controlled=controlled)
    with patch.object(Path, "read_bytes", counted):
        start = time.perf_counter_ns()
        for i in range(rounds):
            snapshots.append(scans.snapshot())
            for j in range(dirty):
                files[(i * dirty + j) % len(files)].write_bytes(bytes([i % 211 + 1]) * size)
            snapshots.append(scans.snapshot())
        snapshots.append(scans.verify())
        ms = (time.perf_counter_ns() - start) / 1e6
    return snapshots, {"bytes": size_read, "reads": calls, "ms": round(ms, 3)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", type=int, default=5)
    args = p.parse_args()
    for rounds, dirty in [(1, 1), (16, 1), (128, 1), (128, 13), (16, 256)]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(256):
                (root / str(i)).touch()
            rows = []
            for k in range(args.pairs):
                pair = {v: sample(root, rounds, dirty, 16384, v) for v in (bool(k % 2), not bool(k % 2))}
                if pair[False][0] != pair[True][0]:
                    raise RuntimeError("different file digests")
                rows.append([pair[False][1], pair[True][1]])
            print(json.dumps(dict(rounds=rounds, dirty=dirty, files=256, fileBytes=16384, pairs=rows,
                                  byteRatio=rows[0][0]["bytes"] / rows[0][1]["bytes"],
                                  medianPairedSpeedup=statistics.median(a["ms"]/b["ms"] for a,b in rows))),
                  flush=True)


if __name__ == "__main__":
    main()
