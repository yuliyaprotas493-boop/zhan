#!/usr/bin/env python3
"""Use the unchanged store, including lock, load, every save and all synchronizations."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from genorg import org_base
from performance.indent_store import StateJson
from performance.measure import hardware, clock


def expected(length):
    # Deterministic snapshots and append records independent of either save path.
    entries = [{"n": n, "text": "组织记录 []\n" + "x"*80} for n in range(length)]
    seed = dict(schema=org_base.SCHEMA, revision=0, board=entries, seq=0,
                stations={f"s{i}": dict(id=i, state="active") for i in range(6)})
    events, checkpoints = [], []
    for i in range(16):
        if i:
            events.append(dict(seq=i, kind="update", at=i*1.5))
        state = {**seed, "revision": i+1, "seq": i}
        raw = json.dumps(state, ensure_ascii=False, sort_keys=True, indent=1).encode()
        log = "".join(json.dumps(e, ensure_ascii=False, sort_keys=True)+"\n" for e in events).encode()
        checkpoints.append((raw, log))
    return seed, events, checkpoints


def sample(root, mode, vectors, fmt, traffic, delta):
    seed, events, checkpoints = vectors
    store = org_base._Store(root)
    syncs = []
    sync = os.fsync

    def flush(fd):
        t = clock()
        sync(fd)
        syncs.append((clock()-t)/1e6)

    proof = hashlib.sha256()
    io, elapsed, used = {}, 0, 0
    count = fmt.encoded
    with patch.object(org_base, "json", fmt if mode == "native" else json), patch("os.fsync", flush):
        for i, (raw, log) in enumerate(checkpoints):
            before = traffic()
            cpu, start = time.process_time_ns(), clock()
            with store.locked():
                doc = store.load() if i else seed.copy()
                doc["seq"] = i
                store.save(doc, [events[i-1]] if i else [])
            elapsed += clock()-start
            used += time.process_time_ns()-cpu
            for k, value in delta(before).items():
                io[k] = io.get(k, 0)+value
            if store.state.read_bytes() != raw or (store.events.read_bytes() if store.events.exists() else b"") != log:
                raise ValueError(f"checkpoint {i} differs")
            proof.update(raw)
            proof.update(log)
    if len(syncs) != 31 or fmt.encoded-count != (16 if mode == "native" else 0):
        raise ValueError("syncs or encodes differ")
    return dict(ms=elapsed/1e6, cpu_ms=used/1e6, io=io, saves=16, syncs=len(syncs),
                fsync_ms=sum(syncs), state_bytes=len(raw), proof=proof.hexdigest())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--library", type=Path, required=True)
    fmt = StateJson(p.parse_args().library)
    app = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-io-load.py")))
    print(json.dumps(dict(hardware=hardware())), flush=True)
    failures = 0
    for length in (32, 256, 2000):
        vectors = expected(length)
        failures += app["series"]("state", length, len(vectors[-1][-1][0]), ["prior", "native"],
                                  lambda root, mode: sample(root, mode, vectors, fmt,
                                                            app["traffic"], app["delta"]))
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
