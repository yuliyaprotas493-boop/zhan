#!/usr/bin/env python3
"""Bounded history, latency, idle cost and watch lifetime under steady reuse."""
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from contextlib import nullcontext

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import CandidateScans, JournalScans, clock, frozen, hardware, mem, summary


def usage(step):
    gc.collect()
    status = Path("/proc/self/status").read_text()
    rss = int(next(s.split()[1] for s in status.splitlines() if s.startswith("VmRSS:")))
    return dict(step=step, rss_kib=rss, fds=len(os.listdir("/proc/self/fd")))


def run(mode, original):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        expected = {}
        for i in range(64):
            body = bytes([i])*1024
            (root / str(i)).write_bytes(body)
            expected[str(i)] = hashlib.sha256(body).hexdigest()
        points = [usage(0)]
        timings = []
        manager = (JournalScans(root) if mode == "journal" else
                   nullcontext((original if mode == "batch1" else CandidateScans)(root, controlled=True)))
        with manager as scan:
            for i in range(2048):
                if i % 8 == 7:
                    name = str((i//8) % 64)
                    body = f"{i:04}".encode()*256
                    expected[name] = hashlib.sha256(body).hexdigest()
                    with scan.writing(name) if mode == "journal" else nullcontext():
                        (root / name).write_bytes(body)
                start = clock()
                result = scan.snapshot()
                timings.append((clock()-start)/1000)
                if result != expected:
                    raise ValueError(f"{mode} mismatch at {i}")
                if i+1 in (128, 512, 1024, 2048):
                    points.append(usage(i+1))
            cpu = time.process_time_ns()
            time.sleep(.25)
            idle = (time.process_time_ns()-cpu)/1e6
            if scan.verify() != expected:
                raise ValueError("final mismatch")
        closed = usage("closed")
        if closed["fds"] != points[0]["fds"]:
            raise ValueError("descriptor leak")
        return dict(mode=mode, checkpoints=len(timings), scan_us=summary(timings),
                    peak_kib=mem(), idle_cpu_250ms=idle, points=points+[closed],
                    fallback=getattr(scan, "fallback", None))


if __name__ == "__main__":
    print(json.dumps({"hardware": hardware()}), flush=True)
    cls = frozen()
    for mode in ["batch1", "scandir", "journal"]:
        print(json.dumps(run(mode, cls)), flush=True)
