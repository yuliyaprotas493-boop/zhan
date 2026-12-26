#!/usr/bin/env python3
"""Separate workspace and ledger scaling. Synthetic datasets only, no real DB paths."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from miniswe_adapter.budget_ledger import BudgetLedger
from performance.measure import hardware, mem, clock, summary
from performance.session_ledger import SessionLedger, VersionLedger
from performance.workspace_pair import copy_pair
from stage_g.org_runner import IGNORE

LEDGERS = {"old": BudgetLedger, "session": SessionLedger, "version": VersionLedger}


def traffic():
    return {k: int(v) for k, v in (s.split(":") for s in Path("/proc/self/io").read_text().splitlines())
            if k in ("read_bytes", "write_bytes", "rchar", "wchar")}


def delta(before):
    return {k: v-before[k] for k, v in traffic().items()}


def append(ledger, number):
    ok, entry = ledger.reserve(10, 10000000, invocation=f"call{number}")
    if not ok:
        raise RuntimeError(entry)
    result = ledger.settle(entry["leaseId"], {"total_tokens": 5, "prompt_tokens": 3,
                                             "completion_tokens": 2}, True)
    if not result["settled"]:
        raise RuntimeError(result)


def ledger_sample(seed, root, mode, count, mixed):
    # Seed connection is closed and checkpointed before making a new private copy.
    shutil.copy2(seed, root / seed.name)
    traffic0, setup = traffic(), clock()
    ledger = LEDGERS[mode](root)
    init_ms = (clock()-setup)/1e6
    times, values = [], []
    expected = count
    try:
        cpu, start = time.process_time_ns(), clock()
        for i in range(128):
            if mixed and i % 16 == 0:
                append(ledger, expected)
                expected += 1
            t = clock()
            row = ledger.snapshot()
            times.append(clock()-t)
            values.append(row)
        elapsed, used = (clock()-start)/1e6, (time.process_time_ns()-cpu)/1e6
        wal = Path(str(ledger.path)+"-wal")
        wal_bytes = wal.stat().st_size if wal.exists() else 0
    finally:
        t = clock()
        if isinstance(ledger, SessionLedger):
            ledger.detach()
        close_ms = (clock()-t)/1e6
    io = delta(traffic0)
    fresh = BudgetLedger(root).snapshot()
    for i, row in enumerate(values):
        n = count + (i//16+1 if mixed else 0)
        if (row["spent"] != 5*n or row["settled"] != n or row["verifiedTokens"] != 5*n
                or row["activeLeases"] or row["pendingTokens"] or row["conflicts"]):
            raise ValueError(f"snapshot mismatch at {i}")
    if values[-1] != fresh:
        raise ValueError("fresh post-close ledger mismatch")
    with closing(sqlite3.connect(ledger.path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("ledger integrity check")
    return dict(ms=elapsed, cpu_ms=used, setup_ms=init_ms, close_ms=close_ms, io=io,
                wal_before_close=wal_bytes, cache_hits=getattr(ledger, "hits", 0), queries=128,
                latency_ns=times, latency_summary=summary(times), commits=16 if mixed else 0,
                proof=hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest())


def workspace_sample(source, root, mode, count, size):
    trees = [root/"base", root/"candidate"]
    before = traffic()
    cpu, start = time.process_time_ns(), clock()
    if mode == "old":
        for target in trees:
            shutil.copytree(source, target, ignore=IGNORE, symlinks=False)
        logical_bytes = count * size * 2
    else:
        metrics = copy_pair(source, *trees, ignore=IGNORE, kernel_threshold=1 if mode == "kernel" else None)
        logical_bytes = metrics["source_bytes"]
    elapsed, used = (clock()-start)/1e6, (time.process_time_ns()-cpu)/1e6
    io = delta(before)
    proof = hashlib.sha256()
    for tree in trees:
        if sum(p.is_file() for p in tree.rglob("*")) != count:
            raise ValueError("file count mismatch")
    for i in range(count):
        rel = f"d{i%8}/{i}"
        paths = [base / rel for base in (source, *trees)]
        stats = [p.stat() for p in paths]
        expected = bytes([i%251])*size
        if (len({(s.st_dev, s.st_ino) for s in stats}) != 3
                or len({(s.st_mode, s.st_size, s.st_mtime_ns) for s in stats}) != 1
                or any(p.read_bytes() != expected for p in paths)):
            raise ValueError("unverified copy")
        proof.update(rel.encode()+hashlib.sha256(expected).digest())
    return dict(ms=elapsed, cpu_ms=used, io=io, logical_source_bytes=logical_bytes,
                destination_bytes=2*count*size, files_checked=count*2, proof=proof.hexdigest())


def series(kind, count, size, modes, fn):
    errors, proof = 0, None
    for k in range(6):
        pivot = k//2 % len(modes)
        order = modes[pivot:]+modes[:pivot]
        for pos, mode in enumerate(reversed(order) if k%2 else order):
            row = dict(kind=kind, n=count, size=size, pair=k, pos=pos, mode=mode)
            try:
                with tempfile.TemporaryDirectory() as dest:
                    row.update(fn(Path(dest), mode))
                    if proof and row["proof"] != proof:
                        raise ValueError("different output")
                    proof = row["proof"]
                    row.update(accepted=1, process_peak_kib=mem())
            except Exception:
                row.update(accepted=0, error=traceback.format_exc())
                errors += 1
            print(json.dumps(row, separators=(",", ":")), flush=True)
    return errors


def main():
    print(json.dumps(dict(hardware=hardware(), sqlite=sqlite3.sqlite_version)), flush=True)
    errors = 0
    kernel = sys.argv[1:] == ["--kernel"]
    if sys.argv[1:] and not kernel:
        raise SystemExit("only --kernel is supported")
    cases = ([(256, 16384), (64, 65536), (16, 262144), (8, 1048576), (8, 2097152), (2, 8388608)]
             if kernel else [(16, 1024), (256, 16384), (1024, 4096), (8, 2097152)])
    for count, size in cases:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            for i in range(count):
                p = source / f"d{i%8}/{i}"
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(bytes([i%251])*size)
            errors += series("workspace", count, size, ["old", "pair", "kernel"] if kernel else ["old", "pair"],
                             lambda dest, mode: workspace_sample(source, dest, mode, count, size))
    if kernel:
        return bool(errors)
    for count in (1, 128, 1024):
        with tempfile.TemporaryDirectory() as tmp:
            seed = SessionLedger(tmp, token_cap=10000000)
            try:
                for i in range(count):
                    append(seed, i)
            finally:
                seed.detach()
            if Path(str(seed.path)+"-wal").exists():
                raise RuntimeError("seed WAL still present")
            for mixed in (False, True):
                errors += series("mixed" if mixed else "query", count, 0, list(LEDGERS),
                                 lambda dest, mode: ledger_sample(seed.path, dest, mode, count, mixed))
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
