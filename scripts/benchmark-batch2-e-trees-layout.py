#!/usr/bin/env python3
"""Distinguish flat and sharded fixtures on the same volume. Never change job layout."""
from collections import defaultdict
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import resource
import runpy
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import hardware, clock
from performance.workspace_pair import copy_pair
from stage_g.org_runner import IGNORE


def sample(dest, layout, traffic, delta):
    # Same payloads, number of files and required metadata. Paths vary by design.
    src, parent = dest/"src", dest/"runs"/"org-0123456789"
    parent.mkdir(parents=True)
    base, candidate = parent/"base", parent/"candidate"
    src.mkdir()
    names = []
    for i in range(256):
        rel = str(i) if layout == "flat" else f"d{i%8}/{i}"
        if layout != "flat" and i < 8:
            (src/rel).parent.mkdir()
        (src/rel).write_bytes(b"0"*16384)
        names.append(rel)
    durations = defaultdict(int)
    counts = defaultdict(int)

    def observe(fn, name):
        def traced(*args, **kwargs):
            key = name
            if name == "open":
                key = "create" if args[1] & os.O_CREAT else "open"
            t = clock()
            result = fn(*args, **kwargs)
            durations[key] += clock()-t
            counts[key] += 1
            return result
        return traced

    with ExitStack() as stack:
        for k in ("open", "close", "utime", "chmod", "listxattr", "read", "write", "stat", "fstat", "mkdir"):
            stack.enter_context(patch.object(os, k, observe(getattr(os, k), k)))
        before = traffic()
        a = resource.getrusage(resource.RUSAGE_SELF)
        t = clock()
        info = copy_pair(src, base, candidate, ignore=IGNORE)
        elapsed = clock()-t
        b = resource.getrusage(resource.RUSAGE_SELF)
        io = delta(before)
    proof = hashlib.sha256()
    for rel in names:
        paths = [tree/rel for tree in (src, base, candidate)]
        stats = [file.stat() for file in paths]
        if (len({(s.st_dev, s.st_ino) for s in stats}) != 3 or info["files"] != len(names)
                or len({(s.st_mode, s.st_size, s.st_mtime_ns) for s in stats}) != 1
                or any(file.read_bytes() != b"0"*16384 for file in paths)):
            raise ValueError("invalid replica")
        proof.update((base/rel).read_bytes())
    return dict(ms=elapsed/1e6, cpu_ms=(b.ru_utime-a.ru_utime+b.ru_stime-a.ru_stime)*1000,
                sys_ms=(b.ru_stime-a.ru_stime)*1000, spans_ms={k: v/1e6 for k, v in durations.items()},
                counts=counts, io=io, proof=proof.hexdigest(), files_checked=len(names)*2)


def main():
    app = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-io-load.py")))
    print(json.dumps(dict(hardware=hardware())), flush=True)
    return bool(app["series"]("layout", 256, 16384, ["flat", "shard"],
                              lambda dest, mode: sample(dest, mode, app["traffic"], app["delta"])))


if __name__ == "__main__":
    sys.exit(main())
