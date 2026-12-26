#!/usr/bin/env python3
"""Only synthetic loopback fixtures. Each variant executes the same run_org and audit."""
import argparse
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.close_check import check_close
from performance.measure import hardware, clock
from performance.session_ledger import SessionLedger, VersionLedger, SessionProxy
from performance.state_write import EncodedStore
from performance.workspace_pair import copy_pair
from stage_g import org_runner

BASE = "7fbd03539578426be64846111267f2edd4855337"
MODES = {
    "legacy": ("legacy",), "old": (), "pair": ("pair",), "session": ("session",), "version": ("version",),
    "plain": ("pair", "session"),
    "encode": ("encode",), "both": ("pair", "version"), "all": ("pair", "version", "encode"),
}


class TwoTrees:
    """Bridge two consecutive copytree calls only in the isolated run_org fixture."""
    rmtree = staticmethod(shutil.rmtree)

    def __init__(self, enabled, counts):
        self.enabled = enabled
        self.counts = counts
        self.next = None
        self.calls = 0

    def copytree(self, source, target, *, ignore, symlinks):
        self.calls += 1
        start = clock()
        if ignore is not org_runner.IGNORE or symlinks is not False or self.calls > 2:
            raise AssertionError("fixture contract changed")
        if self.calls == 1:
            if target.name != "base":
                raise AssertionError("unexpected first copy")
            self.next = (source, target.with_name("candidate"))
            if self.enabled:
                self.counts.update(copy_pair(source, target, self.next[1], ignore=ignore))
        elif (source, target) != self.next:
            raise AssertionError("unexpected second copy")
        if not self.enabled:
            shutil.copytree(source, target, ignore=ignore, symlinks=symlinks)
        self.counts["copy_ms"] += (clock()-start)/1e6
        return target


def independent(shared, workers):
    """New SQLite handles. Check every physical ledger, including workers."""
    for proxy in [shared, *(p for _, p, _ in workers)]:
        ledger = proxy.ledger
        if isinstance(ledger, SessionLedger) and ledger._db is not None:
            raise ValueError("live handle after stop")
        with closing(sqlite3.connect(ledger.path.as_uri()+"?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("damaged SQLite")
            if db.execute("PRAGMA journal_mode").fetchone() != ("wal",):
                raise ValueError("journal mode changed")
            rows = db.execute("SELECT count(*),sum(charged),sum(pending),count(receipt) FROM leases "
                              "WHERE status='settled'").fetchone()
            n = proxy.forwarded
            if rows != (n, n*120, 0, n):
                raise ValueError("independent charge check failed")


def run(mode, nested, detailed):
    previous = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-close.py")))
    runner = previous["run"]
    original = previous["audit"]
    features = MODES[mode]
    counts = dict(copy_ms=0., connections=0, syncs=0, db_bytes=0)
    trees = TwoTrees("pair" in features, counts)
    connect, fsync = sqlite3.connect, os.fsync
    in_core = True

    def connected(*args, **kwargs):
        if in_core:
            counts["connections"] += 1
        return connect(*args, **kwargs)

    def synced(fd):
        if in_core:
            counts["syncs"] += 1
        return fsync(fd)

    def verify(state, proxy, workers, count):
        nonlocal in_core
        in_core = False
        if trees.calls != 2:
            raise ValueError("missing copy")
        result = original(state, proxy, workers, count)
        # Legacy has no drain snapshot. Run the same receipt and independent
        # durability audit in every mode, plus the stricter guard on wake modes.
        if "legacy" not in features:
            check_close(proxy, state["budget"], [w[1] for w in workers])
        independent(proxy, workers)
        counts["cache_hits"] = sum(getattr(p.ledger, "hits", 0) for p in [proxy, *(w[1] for w in workers)])
        counts["db_bytes"] = sum(p.ledger.path.stat().st_size for p in [proxy, *(w[1] for w in workers)])
        return result

    with ExitStack() as stack:
        bindings = dict(audit=verify)
        if "session" in features or "version" in features:
            bindings["WakeBudgetProxy"] = SessionProxy
            ledger = VersionLedger if "version" in features else SessionLedger
            stack.enter_context(patch("miniswe_adapter.budget_proxy.BudgetLedger", ledger))
        if "encode" in features:
            stack.enter_context(patch("genorg.organization._Store", EncodedStore))
        from genorg.organization import _Store
        save = _Store.save
        counts.update(store_ms=0., saves=0)

        def saved(*args, **kwargs):
            start = clock()
            result = save(*args, **kwargs)
            counts["store_ms"] += (clock()-start)/1e6
            counts["saves"] += 1
            return result

        stack.enter_context(patch.object(_Store, "save", saved))
        stack.enter_context(patch.dict(runner.__globals__, **bindings))
        stack.enter_context(patch.object(org_runner, "shutil", trees))
        stack.enter_context(patch("sqlite3.connect", connected))
        stack.enter_context(patch("os.fsync", synced))
        result = runner("baseline" if "legacy" in features else "walk", False, nested, detailed)
    # check_close intentionally calls stop again, invalidating this earlier probe.
    result.pop("release_to_stop_ms", None)
    result.update(counts)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", choices=MODES, nargs="+", default=["old", "session", "plain", "both"])
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--child", choices=MODES)
    parser.add_argument("--shared", action="store_true")
    parser.add_argument("--phases", action="store_true")
    args = parser.parse_args()
    if args.child:
        print(json.dumps(run(args.child, not args.shared, args.phases)))
        return
    if args.pairs < 1 or len(set(args.modes)) != len(args.modes):
        parser.error("positive pair count and unique modes required")
    print(json.dumps(dict(hardware=hardware(), reference=BASE, sqlite=sqlite3.sqlite_version,
                          nested=not args.shared, phases=args.phases, modes=args.modes,
                          pairs=args.pairs)), flush=True)
    errors, proof = 0, None
    for k in range(args.pairs):
        pivot = (k//2) % len(args.modes)
        order = args.modes[pivot:] + args.modes[:pivot]
        for pos, mode in enumerate(reversed(order) if k % 2 else order):
            row = dict(pair=k, pos=pos, mode=mode)
            try:
                t = clock()
                command = [sys.executable, __file__, "--child", mode]
                if args.shared:
                    command.append("--shared")
                if args.phases:
                    command.append("--phases")
                child = subprocess.run(command, capture_output=True, text=True, timeout=90)
                row["process_ms"] = (clock()-t)/1e6
                if child.returncode:
                    raise RuntimeError(child.stderr)
                row.update(json.loads(child.stdout))
                if proof and proof != row["proof"]:
                    raise ValueError("different outputs")
                proof = row["proof"]
            except Exception:
                row.update(error=traceback.format_exc(), accepted=0)
            errors += 1-row["accepted"]
            print(json.dumps(row, separators=(",", ":")), flush=True)
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
