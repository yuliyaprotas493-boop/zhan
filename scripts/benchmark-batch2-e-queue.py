#!/usr/bin/env python3
"""Bounded local CPU and file work. No model agents, private data or shared writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import subprocess
import tempfile
import threading
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import CandidateScans, clock, hardware, mem, summary

SLOTS = (1, 4, 8, 16, 32, 64)
JOBS = 128
UNIT = 131072
BLOCKS = {"short": 1, "long": 128}


def rss():
    return int(next(line.split()[1] for line in Path("/proc/self/status").read_text().splitlines()
                    if line.startswith("VmRSS:")))


def fixture(kind, root):
    if kind == "file":
        for i in range(JOBS):
            folder = root / str(i)
            folder.mkdir()
            for j in range(8):
                (folder / str(j)).write_bytes(bytes([i, j])*2048)
        return [{str(j): hashlib.sha256(bytes([i, j])*2048).hexdigest()
                 for j in range(8)} for i in range(JOBS)]
    # Independent one-shot digest, in a different chunking from the worker.
    return [hashlib.sha256(bytes([i, 255-i])*(UNIT//2*BLOCKS[kind])).digest() for i in range(JOBS)]


def measure(kind, slots, root, expected):
    lock = threading.Lock()
    running = peak = 0

    def compute(i):
        nonlocal running, peak
        begin = clock()
        with lock:
            running += 1
            peak = max(running, peak)
        try:
            if kind == "file":
                scan = CandidateScans(root / str(i), controlled=True)
                initial, hot = scan.snapshot(), scan.snapshot()
                result = scan.verify()
                good = initial == hot == result == expected[i]
            else:
                data = bytes([i, 255-i])*(UNIT//2)
                h = hashlib.sha256()
                for _ in range(BLOCKS[kind]):
                    h.update(data)
                good = h.digest() == expected[i]
            return i, begin, clock(), good
        finally:
            with lock:
                running -= 1

    phases = []
    pool = ThreadPoolExecutor(max_workers=slots)
    try:
        for phase in ["cold", "hot"]:
            peak = index = 0
            pending, success = set(), set()
            service, latency, queue, errors = [], [], [], []
            cpu = time.process_time_ns()
            start = clock()
            while pending or index < JOBS:
                while len(pending) < 2*slots and index < JOBS:
                    pending.add(pool.submit(compute, index))
                    index += 1
                finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                for job in finished:
                    try:
                        i, begin, finish, good = job.result()
                        if not good or i in success:
                            raise ValueError(f"invalid result {i}")
                        success.add(i)
                        queue.append((begin-start)/1e6)
                        latency.append((finish-start)/1e6)
                        service.append((finish-begin)/1e6)
                    except Exception:
                        errors.append(traceback.format_exc())
            wall = (clock()-start)/1e6
            cpu = (time.process_time_ns()-cpu)/1e6
            phases.append(dict(phase=phase, ms=wall, cpu_ms=cpu, rss_kib=mem(), current_kib=rss(),
                               active_peak=peak, threads=threading.active_count()-1, errors=errors,
                               latency=summary(latency), queue=summary(queue), service=summary(service),
                               accepted=len(success), per_second=len(success)*1000/wall))
        t = time.process_time_ns()
        time.sleep(.1)
        idle = (time.process_time_ns()-t)/1e6
    finally:
        t = clock()
        pool.shutdown()
        close = (clock()-t)/1e6
    return dict(phases=phases, idle_cpu_100ms=idle, shutdown_ms=close, closed_kib=rss(),
                remaining=threading.active_count()-1, jobs=JOBS,
                input_bytes_each=UNIT*BLOCKS[kind] if kind in BLOCKS else 8*4096)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", type=int, default=5)
    p.add_argument("--child", nargs=2)
    args = p.parse_args()
    if args.child:
        kind, slots = args.child
        # Additional per-process address-space guard. No change to the machine.
        limit = 8_000_000_000
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if soft == resource.RLIM_INFINITY or soft > limit:
            resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = fixture(kind, root)
            print(json.dumps(measure(kind, int(slots), root, expected)))
        return
    print(json.dumps({"hardware": hardware()}), flush=True)
    failed = 0
    for k in range(args.pairs):
        for kind in ("short", "long", "file"):
            for slots in SLOTS[::(-1 if k % 2 else 1)]:
                row = dict(pair=k, kind=kind, slots=slots)
                try:
                    cg = Path("/sys/fs/cgroup")
                    if int((cg / "memory.current").read_text()) > 6_000_000_000:
                        raise RuntimeError("insufficient headroom to continue")
                    child = subprocess.run([sys.executable, __file__, "--child", kind, str(slots)],
                                           text=True, capture_output=True, timeout=90)
                    if child.returncode:
                        raise RuntimeError(child.stderr)
                    row.update(json.loads(child.stdout))
                    if row["remaining"] or any(p["accepted"] != JOBS for p in row["phases"]):
                        raise ValueError("failed verification or unreleased threads")
                except Exception:
                    row.update(error=traceback.format_exc())
                    failed += 1
                print(json.dumps(row, separators=(",", ":")), flush=True)
                if "error" in row:
                    break
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
