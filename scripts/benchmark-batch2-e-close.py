#!/usr/bin/env python3
"""Paired six-seat loopback runs. Factory substitutions exist only in child processes."""
import argparse
from contextlib import ExitStack
import cProfile
import hashlib
import json
import os
from pathlib import Path
import pstats
import runpy
import subprocess
import sys
import threading
import time
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from miniswe_adapter.budget_proxy import BudgetProxy
from performance.fresh_tree import fresh_hashes, fresh_revision
from performance.measure import clock, hardware
from performance.wakeup_proxy import WakeBudgetProxy
from performance.seat_fixture import nested

MODES = ("baseline", "poll", "wake", "walk")


class ShortPoll(BudgetProxy):
    """Comparison only. Retains the original daemon request threads."""
    def start(self):
        self.thread = threading.Thread(target=self.server.serve_forever, args=(.005,), daemon=True)
        return super().start()


def audit(state, proxy, workers, count):
    budget = state["budget"]
    snap = proxy.ledger.snapshot()
    entries = proxy.ledger.entries()
    calls = budget["calls"]
    handoffs = [(h["fromSeat"], h["changes"]) for h in state["handoffs"]]
    expected = [(f"s{i}", dict(added=[], modified=[str(i+1)], deleted=[])) for i in range(6)]
    if handoffs != expected or state["candidateRevision"] != "cr-79a74dc6d8364f151a2a":
        raise ValueError("different handoff or version")
    roles = ["planner"] + ["worker"]*(count-2) + ["reviewer"]
    if [c["role"] for c in calls] != roles or len(entries) != count or len(workers) != count-2:
        raise ValueError("call identity count differs")
    if set(entries) != {c["invocation"] for c in calls}:
        raise ValueError("ledger invocation mismatch")
    for call in calls:
        row = entries[call["invocation"]]
        if not (call["forwarded"] and call["httpStatus"] == 200
                and row["status"] == "settled" and not row["pending"]
                and row["charged"] == call["chargedTokens"] == 120
                and row["lease_id"] == call["leaseId"]
                and row["receipt"] == call["receiptId"] == call["invocation"]):
            raise ValueError("receipt or amount mismatch")
    for i, (key, local, _) in enumerate(workers):
        local_state = local.ledger.snapshot()
        local_row = local.ledger.lookup(key)
        if not (calls[i+1]["invocation"] == key and calls[i+1]["seatId"] == f"s{i}"
                and local_state["calls"] == local_state["settled"] == local.forwarded == 1
                and local_state["spent"] == local_state["verifiedTokens"] == 120
                and local_state["activeLeases"] == local_state["pendingCalls"] == 0
                and local_row["receipt"] == key and not local.thread.is_alive()
                and local.server.fileno() == -1 and getattr(local, "final_snapshot", local_state) == local_state):
            raise ValueError("worker and shared ledger disagree")
    spent = count*120
    required = dict(spent=spent, prompt=count*100, completion=count*20, settled=count, activeLeases=0,
                    activeReserved=0, pendingCalls=0, pendingTokens=0, calls=count, verifiedTokens=spent,
                    unknownUsage=0, costUnknownCalls=count, knownCostUsd=None, conflicts=0)
    if (any(snap[k] != v for k, v in required.items()) or budget["ledgerSpentTokens"] != spent
            or budget["stepsUsed"] != count or budget["remainingTokens"] != 100000-spent
            or budget["cost_usd"] is not None or proxy.forwarded != count or proxy.blocked != 0):
        raise ValueError("durable and reported usage differ")
    if getattr(proxy, "final_snapshot", snap) != snap:
        raise ValueError("final ledger moved after close")
    if proxy.thread.is_alive() or proxy.server.fileno() != -1:
        raise ValueError("listener left running")
    evidence = [state["candidateRevision"], state["finalChanges"], handoffs, required,
                state["reviewPassed"], state["artifactIntegrity"]["ok"]]
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()


def measure_phases(stack, costs):
    """Inclusive, overlapping call spans. Install only for run_org, never the audit."""
    def watch(name):
        module, attr = name.rsplit(".", 1)
        from pkgutil import resolve_name
        original = getattr(resolve_name(module), attr)
        spans = costs[name] = []

        def timed(*args, **kwargs):
            t = clock()
            try:
                return original(*args, **kwargs)
            finally:
                spans.append((clock()-t)/1e6)

        stack.enter_context(patch(name, timed))

    for name in [
        "shutil.copytree", "stage_g.org_runner.project_context", "stage_g.org_runner.OrgRun.save",
        "stage_g.org_runner.OrgRun._genorg", "stage_g.org_planner.OrgPlanner.plan",
        "genorg.org_base._Store.save", "stage_g.org_runner.tree_hashes",
        "stage_g.org_runner.candidate_revision", "stage_g.scan.tree_hashes",
        "miniswe_adapter.host_acceptance.run_functional", "miniswe_adapter.host_acceptance.candidate_revision",
        "miniswe_adapter.host_acceptance.size_and_safety_gate", "stage_g.budget.UnifiedBudget.chat",
        "miniswe_adapter.budget_ledger.BudgetLedger.snapshot", "miniswe_adapter.budget_ledger.BudgetLedger.reserve",
        "miniswe_adapter.budget_ledger.BudgetLedger.settle", "stage_g.budget._Control.save_state",
    ]:
        watch(name)


def run(mode, profile, with_seats, phases=False):
    workers = []
    fixture = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-flow.py")))
    runner = fixture["run_org"]
    base = {"baseline": BudgetProxy, "poll": ShortPoll}.get(mode, WakeBudgetProxy)
    proxies, times, metrics = [], {}, {}
    profiler = cProfile.Profile() if profile else None

    class Observed(base):
        def start(self):
            proxies.append(self)
            return super().start()

        def release(self, *args, **kwargs):
            result = super().release(*args, **kwargs)
            times["release"] = clock()
            return result

        def stop(self):
            times["stop"] = clock()
            return super().stop()

    def checked(*args, **kwargs):
        with ExitStack() as recording:
            if phases:
                measure_phases(recording, metrics.setdefault("phases_ms", {}))
            cpu, start = time.process_time_ns(), clock()
            if profiler:
                profiler.enable()
            state = runner(*args, **kwargs)
            if profiler:
                profiler.disable()
            end = clock()
            metrics.update(ms=(end-start)/1e6, cpu_ms=(time.process_time_ns()-cpu)/1e6)
        proxy, = proxies
        metrics.update(proof=audit(state, proxy, workers, 8 if with_seats else 2),
                       release_to_stop_ms=(times["stop"]-times["release"])/1e6,
                       audit_ms=(clock()-end)/1e6, settled=state["budget"]["stepsUsed"],
                       spent=state["budget"]["ledgerSpentTokens"], pending=state["budget"]["pendingTokens"])
        return state

    start_fds = len(os.listdir("/proc/self/fd"))
    start_threads = set(threading.enumerate())
    with ExitStack() as stack:
        # Measure proxy drain in isolation. The optional persistent Rust worker
        # otherwise owns two pipes and an idle reaper beyond the measured run.
        # Use the same one-shot Rust CLI on both sides, never skip a check.
        stack.enter_context(patch.dict(os.environ, CONSOLE_CORE_STREAM="0"))
        stack.enter_context(patch.dict(fixture["run"].__globals__, run_org=checked))
        stack.enter_context(patch("stage_g.budget.BudgetProxy", Observed))
        if mode == "walk":
            stack.enter_context(patch("stage_g.org_runner.tree_hashes", fresh_hashes))
            stack.enter_context(patch("stage_g.org_runner.candidate_revision", fresh_revision))
        if with_seats:
            result = nested(checked, base, fixture["observe"], workers)
        else:
            result = fixture["run"]("scandir")
    result["with_audit_ms"] = result["ms"]
    result.update(metrics, rust_transport="cli", extra_fds=len(os.listdir("/proc/self/fd")) - start_fds,
                  extra_threads=len(set(threading.enumerate()) - start_threads))
    if result["extra_fds"] or result["extra_threads"]:
        result.update(accepted=0, error="resource imbalance")
    if profiler:
        stats = pstats.Stats(profiler)
        result["profile"] = sorted(
            [[Path(f).name, line, name, n, round(own*1000, 4), round(total*1000, 4)]
             for (f, line, name), (_, n, own, total, _) in stats.stats.items() if total > .001],
            key=lambda r: -r[-1])
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", type=int, default=10)
    p.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    p.add_argument("--nested", action="store_true")
    p.add_argument("--profile", action="store_true")
    p.add_argument("--phases", action="store_true")
    p.add_argument("--child", choices=MODES)
    args = p.parse_args()
    if args.child:
        print(json.dumps(run(args.child, args.profile, args.nested, args.phases)))
        return
    if args.pairs < 1 or len(set(args.modes)) != len(args.modes):
        p.error("positive pair count and distinct modes required")
    print(json.dumps(dict(hardware=hardware(), profile=args.profile, nested=args.nested, phases=args.phases)), flush=True)
    failures, proof = 0, None
    for k in range(args.pairs):
        pivot = k//2 % len(args.modes)
        order = args.modes[pivot:] + args.modes[:pivot]
        for pos, mode in enumerate(reversed(order) if k % 2 else order):
            row = dict(pair=k, pos=pos, mode=mode)
            try:
                t = clock()
                cmd = [sys.executable, __file__, "--child", mode]
                if args.nested:
                    cmd.append("--nested")
                if args.phases:
                    cmd.append("--phases")
                child = subprocess.run(cmd + (["--profile"] if args.profile else []),
                                       timeout=90, capture_output=True, text=True)
                row["process_ms"] = (clock()-t)/1e6
                if child.returncode:
                    raise RuntimeError(child.stderr)
                row.update(json.loads(child.stdout))
                if proof is not None and proof != row["proof"]:
                    raise ValueError("different outputs across samples")
                if row["accepted"]:
                    proof = row["proof"]
            except Exception:
                row.update(error=traceback.format_exc(), accepted=0)
            failures += 1-row["accepted"]
            print(json.dumps(row, separators=(",", ":")), flush=True)
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
