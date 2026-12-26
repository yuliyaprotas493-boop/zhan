#!/usr/bin/env python3
"""Compare idle wakeups and active drains with loopback responses. No external calls."""
from concurrent.futures import ThreadPoolExecutor
import gc
import json
import os
from pathlib import Path
import resource
import runpy
import sys
import tempfile
import threading
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from miniswe_adapter.budget_proxy import BudgetProxy
from performance.measure import clock, hardware, mem
from performance.test_batch2_e_close import send, reply
from performance.wakeup_proxy import WakeBudgetProxy
from stage_g.budget import _Control
from stage_g.tests.mock_upstream import MockUpstream

poll = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-close.py")))["ShortPoll"]
FACTORIES = {"baseline": BudgetProxy, "poll": poll, "wake": WakeBudgetProxy}


def usage():
    return dict(fds=len(os.listdir("/proc/self/fd")), threads=threading.active_count(),
                rss_kib=int(next(line.split()[1] for line in Path("/proc/self/status").read_text().splitlines()
                                 if line.startswith("VmRSS:"))))


def idle(root, factory):
    wakes = 0

    def tick():
        nonlocal wakes
        wakes += 1

    t = clock()
    proxy = factory(_Control(root, 10000), "http://127.0.0.1", lambda: "")
    proxy.server.service_actions = tick
    proxy.start()
    setup = (clock()-t)/1e6
    try:
        t, cpu = clock(), time.process_time_ns()
        switches = resource.getrusage(resource.RUSAGE_SELF).ru_nvcsw
        time.sleep(1.1)
        switches = resource.getrusage(resource.RUSAGE_SELF).ru_nvcsw-switches
        wall, used = (clock()-t)/1e6, (time.process_time_ns()-cpu)/1e6
        ticks = wakes
    finally:
        t = clock()
        proxy.stop()
        close = (clock()-t)/1e6
    return dict(ms=wall, cpu_ms=used, setup_ms=setup, close_ms=close,
                voluntary_switches=switches, service_ticks=ticks, requests=proxy.forwarded)


def drain(root, factory, known):
    """Start shutdown only after the upstream has witnessed the actual forward."""
    entered, resume = threading.Event(), threading.Event()

    def respond(body, n):
        entered.set()
        if not resume.wait(5):
            raise RuntimeError("fixture response deadline")
        return reply("settled") if known else (503, {})

    upstream = MockUpstream(respond)
    proxy = factory(_Control(root, 10000), upstream.base, lambda: "").start()
    try:
        with ThreadPoolExecutor(1) as callers:
            pending = callers.submit(send, proxy, "inflight")
            try:
                if not entered.wait(3):
                    raise ValueError("no forward")
                prior = proxy.ledger.snapshot()
                release = threading.Timer(.65, resume.set)
                release.start()
                t = clock()
                proxy.stop()
                close = (clock()-t)/1e6
                at_return = proxy.ledger.snapshot()
                status = pending.result(timeout=5)
                release.join()
                completed = (clock()-t)/1e6
            finally:
                resume.set()
        current = proxy.ledger.snapshot()
        if (len(upstream.requests) != 1 or prior["activeLeases"] != 1 or current["activeLeases"]
                or status != (200 if known else 503)
                or current["spent"] != (13 if known else prior["activeReserved"])
                or current["pendingTokens"] != (0 if known else prior["activeReserved"])):
            raise ValueError("wrong final charge")
        return dict(close_ms=close, completion_ms=completed, status=status,
                    active_at_return=at_return["activeLeases"], pending_at_return=at_return["pendingTokens"],
                    spent_at_return=at_return["spent"], settled_at_return=at_return["settled"],
                    spent=current["spent"], pending=current["pendingTokens"],
                    requests=len(upstream.requests), reserved=prior["activeReserved"])
    finally:
        upstream.close()


def soak(root):
    result = [usage()]
    for i in range(512):
        folder = root / str(i)
        proxy = WakeBudgetProxy(_Control(folder, 10000), "http://127.0.0.1", lambda: "").start()
        proxy.stop()
        if proxy.thread.is_alive() or proxy.server.fileno() != -1:
            raise RuntimeError("incomplete cleanup")
        del proxy
        if i+1 in (32, 128, 256, 512):
            gc.collect()
            result.append(dict(cycles=i+1, **usage()))
    if any(r["fds"] != result[0]["fds"] or r["threads"] != result[0]["threads"] for r in result):
        raise RuntimeError("leak")
    return result


def main():
    print(json.dumps(dict(hardware=hardware())), flush=True)
    errors = 0
    for kind, pairs in [("idle", 5), ("known", 3), ("unknown", 3)]:
        for i in range(pairs):
            for mode in list(FACTORIES)[::(-1 if i%2 else 1)]:
                row = dict(kind=kind, pair=i, mode=mode)
                try:
                    before = usage()
                    with tempfile.TemporaryDirectory() as tmp:
                        args = (Path(tmp), FACTORIES[mode])
                        row.update(idle(*args) if kind == "idle" else drain(*args, kind == "known"))
                    after = usage()
                    row.update(extra_fds=after["fds"]-before["fds"], extra_threads=after["threads"]-before["threads"])
                    if row["extra_fds"] or row["extra_threads"] or (mode == "wake" and row.get("active_at_return")):
                        raise RuntimeError("drain or resource check failed")
                except Exception:
                    row["error"] = traceback.format_exc()
                    errors += 1
                print(json.dumps(row), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(dict(kind="soak", points=soak(Path(tmp)), peak_kib=mem())), flush=True)
    sys.exit(bool(errors))


if __name__ == "__main__":
    main()
