#!/usr/bin/env python3
"""Same offline six-seat nested workload across pinned worktrees."""
import argparse
from contextlib import ExitStack, closing
import hashlib
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIRST = "0f057e5533f7ca0a09e28d92e3fa2f5d429059e6"
PREV = "681fda3b9ceb6d6975ada88373ab175fcbc3ef17"
BASE = "25429370a455fc7f1d9177128e66470ca02c3ed6"
PROOF = "3bd344ed29b586f6294d6446924285575309f4c53bf495e39d080fc96ca8c7f3"
MODES = ("first", "previous", "integration", "wired", "tuned", "pool", "shared_only", "seat_only", "best")
clock = time.perf_counter_ns


def io():
    return {k: int(v) for k, v in (s.split(":") for s in Path("/proc/self/io").read_text().splitlines())
            if k in ("read_bytes", "write_bytes", "rchar", "wchar")}


def independent(shared, workers, integrated):
    from miniswe_adapter import host_acceptance as host
    from stage_e.evidence_progress import candidate_revision
    from stage_g.artifacts import tree_hashes
    folder = shared.control.run_dir.parent
    state = json.loads((folder/"org.json").read_text())
    root = folder/"genorg-state"
    doc = json.loads((root/"organization-state.json").read_text())
    events = [json.loads(line) for line in (root/"organization-events.jsonl").read_text().splitlines()]
    if (doc["revision"] != 16 or doc["seq"] != 15 or len(doc["stations"]) != 6
            or any(s["state"] != "done" for s in doc["stations"].values())
            or [e["seq"] for e in events] != list(range(1, 16))):
        raise ValueError("incomplete organization state")
    base, cand = folder/"base", folder/"candidate"
    gate = host.size_and_safety_gate(base, cand, ROOT/"docs/size-ratchet.json")
    if (not state["passed"] or not state["reviewPassed"] or not gate["passed"]
            or state["acceptance"][-1]["sizeAndSafetyGate"] != gate
            or candidate_revision(cand) != state["candidateRevision"]):
        raise ValueError("independent gate")
    expected = {str(i): hashlib.sha256(b"0"*16384).hexdigest() for i in range(256)}
    if tree_hashes(base) != expected:
        raise ValueError("base")
    expected.update({str(i): hashlib.sha256(f"result {i}\n".encode()).hexdigest() for i in range(1,7)})
    if tree_hashes(cand) != expected:
        raise ValueError("candidate")
    links = {}
    for p in [shared]+[w[1] for w in workers]:
        if getattr(p.ledger, "_conns", []) or getattr(p.ledger, "_db", None) is not None:
            raise ValueError("retained ledger")
        with closing(sqlite3.connect(p.ledger.path.as_uri()+"?mode=ro", uri=True)) as db:
            if db.execute("pragma integrity_check").fetchone() != ("ok",):
                raise ValueError("damaged ledger")
            db.row_factory = sqlite3.Row
            records = list(db.execute("select * from leases"))
            if len(records) != (8 if p is shared else 1):
                raise ValueError("missing ledger entries")
            for r in records:
                if r["status"] != "settled" or r["pending"] or r["charged"] != 120 or not r["receipt"]:
                    raise ValueError("unsettled")
                if integrated:
                    digest = r["payload_hash"]
                    if len(digest) != 64 or r["dispatch_state"] != "settled":
                        raise ValueError("dispatch/receipt mismatch")
                    if p is shared:
                        links[r["invocation"]] = digest
                    elif links[r["invocation"]] != digest:
                        raise ValueError("nested payload mismatch")


def one(mode, target):
    sys.path[:0] = [str(target/"backend"), str(ROOT/"backend")]
    os.environ["CONSOLE_CORE_STREAM"] = "0"
    from stage_g import budget, org_runner
    from miniswe_adapter.budget_proxy import BudgetProxy
    from miniswe_adapter import host_acceptance as host
    from performance.seat_fixture import nested
    from performance.wakeup_proxy import WakeBudgetProxy
    from performance.close_check import check_close
    from genorg.org_base import _Store
    def script(label):
        # Always load the same workload/audit driver. Dependencies come from target.
        return runpy.run_path(str(ROOT/"scripts"/("benchmark-batch2-e-"+label+".py")))
    audit, observe = script("close")["audit"], script("flow")["observe"]
    if not Path(budget.__file__).resolve().is_relative_to(target):
        raise ValueError("wrong import")
    active = mode in ("wired", "tuned", "pool")
    shared_cls = local_cls = budget.BudgetProxy
    if active and not issubclass(shared_cls, WakeBudgetProxy):
        raise ValueError("patch missing")
    if mode == "shared_only":
        shared_cls = WakeBudgetProxy
    if mode == "seat_only":
        local_cls = WakeBudgetProxy
    if mode == "pool":
        from performance.lifecycle import BoundedProxy
        shared_cls = BoundedProxy
    if mode in ("previous","best"):
        from performance.session_ledger import SessionProxy, VersionLedger
        shared_cls = local_cls = SessionProxy
    workers, proxies, starts, stops, saves = [], [], [], [], []
    counts = dict(copy_ms=0.)
    fd = lambda: len(os.listdir("/proc/self/fd"))
    samples = [fd()]
    threads = set(threading.enumerate())
    result = {}

    def timed(cls, owner):
        class Observed(cls):
            def __init__(self, *a, **kw):
                self.begin = clock()
                super().__init__(*a, **kw)
            def start(self):
                p = super().start()
                starts.append((clock()-self.begin)/1e6)
                if owner:
                    proxies.append(self)
                return p
            def reserve(self, *a, **kw):
                v = super().reserve(*a, **kw)
                samples.append(fd())
                return v
            def stop(self):
                live = self.thread.is_alive()
                t = clock()
                super().stop()
                if live:
                    stops.append((clock()-t)/1e6)
        return Observed

    def measured(*a, **kw):
        before = io()
        cpu, t = time.process_time_ns(), clock()
        state = org_runner.run_org(*a, **kw)
        result.update(ms=(clock()-t)/1e6, cpu_ms=(time.process_time_ns()-cpu)/1e6)
        result["io"] = {k:v-before[k] for k,v in io().items()}
        shared, = proxies
        proof = audit(state, shared, workers, 8)
        if active or mode in ("previous","best"):
            check_close(shared, state["budget"], [w[1] for w in workers])
        # Reference replay uses original functions, and is outside run_org.
        with patch.object(host, "_files", original_files):
            independent(shared, workers, mode not in ("first", "previous", "best"))
        result.update(proof=proof, pending=state["budget"]["pendingTokens"], settled=state["budget"]["stepsUsed"],
                      spent=state["budget"]["ledgerSpentTokens"])
        return state

    original_files = host._files
    save = _Store.save
    def saving(*a, **kw):
        t = clock()
        v = save(*a, **kw)
        saves.append((clock()-t)/1e6)
        return v
    with ExitStack() as stack:
        if mode in ("previous","best"):
            stack.enter_context(patch("miniswe_adapter.budget_proxy.BudgetLedger", VersionLedger))
        combo = mode in ("previous", "best", "tuned", "pool")
        trees = script("io")["TwoTrees"](combo, counts)
        stack.enter_context(patch.object(org_runner, "shutil", trees))
        if mode == "best":
            from performance.fd_pair import fd_pair
            from performance.indent_store import StateJson
            writer = StateJson(target.parent/"previous-indent.so")
            stack.enter_context(patch("genorg.org_base.json",writer))
            stack.enter_context(patch.dict(trees.copytree.__globals__,copy_pair=fd_pair))
        if combo:
            from performance import fresh_tree, host_walk, artifact_walk
            for name, fn in (("stage_g.org_runner.candidate_revision", fresh_tree.fresh_revision),
                             ("stage_g.org_runner.tree_hashes", fresh_tree.fresh_hashes),
                             ("stage_g.scan.tree_hashes", artifact_walk.hashes),
                             ("miniswe_adapter.host_acceptance.candidate_revision", host_walk.revision),
                             ("miniswe_adapter.host_acceptance._files", host_walk.inventory)):
                stack.enter_context(patch(name, fn))
        stack.enter_context(patch.object(budget,"BudgetProxy",timed(shared_cls,True)))
        stack.enter_context(patch.object(_Store,"save",saving))
        row = nested(measured, timed(local_cls,False), observe, workers)
    if mode == "best" and writer.encoded!=16:
        raise ValueError("historical formatter not used")
    row["with_audit_ms"] = row.pop("ms")
    row.update(result, **counts, starts=starts, stops=stops, start_ms=sum(starts),
               stop_ms=sum(stops), life_ms=sum(starts)+sum(stops), store_ms=sum(saves),
               fd_observed=max(samples), extra_fds=fd()-samples[0],
               extra_threads=len(set(threading.enumerate())-threads))
    if (row["proof"] != PROOF or row["extra_fds"] or row["extra_threads"] or row["pending"]
            or len(starts)!=7 or len(stops)!=7 or len(saves)!=16 or trees.calls!=2):
        row.update(accepted=0,error="failed evidence or teardown")
    return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trees", type=Path, required=True)
    parser.add_argument("--modes", choices=MODES, nargs="+", default=list(MODES[:5]))
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--child", choices=MODES)
    a = parser.parse_args()
    roots = dict(first=a.trees/"first", previous=a.trees/"prev", best=a.trees/"prev",
                 **{m:a.trees/"wired" for m in ("wired","tuned","pool")})
    # This checkout now uses LifecycleProxy. Never label it as the polling baseline.
    for label in ("integration", "shared_only", "seat_only"):
        roots[label] = a.trees / "integration"
    if a.child:
        print(json.dumps(one(a.child,roots.get(a.child, ROOT).resolve())))
        return
    sys.path.insert(0,str(ROOT/"backend"))
    from performance.measure import hardware
    for name, root in roots.items():
        if name in a.modes:
            sha = subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
            if sha != dict(first=FIRST,previous=PREV,best=PREV).get(name,BASE):
                raise ValueError("worktree revision")
    print(json.dumps(dict(hardware=hardware(),sqlite=sqlite3.sqlite_version,modes=a.modes,
                          pairs=a.pairs,first=FIRST,previous=PREV,integration=BASE)),flush=True)
    errors = 0
    for k in range(a.pairs):
        pivot = k//2 % len(a.modes)
        order = a.modes[pivot:]+a.modes[:pivot]
        for i,m in enumerate(order[::-1] if k%2 else order):
            row = dict(pair=k,pos=i,mode=m)
            try:
                t = clock()
                r = subprocess.run([sys.executable,__file__,"--trees",str(a.trees),"--child",m],
                                   capture_output=True,text=True,timeout=90)
                row["process_ms"] = (clock()-t)/1e6
                if r.returncode:
                    raise RuntimeError(r.stderr)
                row.update(json.loads(r.stdout))
            except Exception:
                row.update(accepted=0,error=traceback.format_exc())
            errors += 1-row["accepted"]
            print(json.dumps(row,separators=(",",":")),flush=True)
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
