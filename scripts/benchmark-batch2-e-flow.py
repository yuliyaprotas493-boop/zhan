#!/usr/bin/env python3
"""Offline Stage G execution with the repository's loopback and seat fixtures."""
import argparse
from contextlib import ExitStack
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import CandidateScans, Counts, clock, disk, frozen, hardware, mem
from stage_g.org_runner import OrgRun, UnifiedBudget, run_org
from stage_g.registry import KEY_ENV
from stage_g.tests.test_stage_g import MockUpstream, REG, chat_reply, fake_seat_factory, seat


def observe(stack, owner, name, timings):
    original = getattr(owner, name)

    @wraps(original)
    def timed(*args, **kwargs):
        t = clock()
        try:
            return original(*args, **kwargs)
        finally:
            timings[name] = (clock()-t)/1e6

    stack.enter_context(patch.object(owner, name, timed))


def run(mode):
    original = frozen()
    parts = [seat(f"s{i}", share=.15, deps=[f"s{i-1}"] if i else []) for i in range(6)]
    plan = dict(mode="team", rationale="offline", reviewer={"model": "glm-5.3-flash"}, seats=parts)
    files = {str(i): f"result {i}\n" for i in range(1, 7)}
    checks = " && ".join(f'grep -qx "result {i}" {i}' for i in files)

    def respond(body, n):
        if n == 1:
            return chat_reply(json.dumps(plan), model=body["model"])
        prompt = json.loads(body["messages"][-1]["content"])
        expected = [f"--- {i}\n{content}" for i, content in files.items()]
        ok = (n == 2 and body["model"] == plan["reviewer"]["model"]
              and prompt["hostAcceptance"]["passed"] and prompt["changedFileContents"] == expected)
        return chat_reply(json.dumps({"verdict": "pass" if ok else "fail"}), model=body["model"])

    def write(i, candidate, task):
        (candidate / str(i)).write_text(files[str(i)])
        return dict(returncode=0, exitStatus="Submitted")

    costs = []

    class Observed(CandidateScans if mode == "scandir" else original):
        def snapshot(self):
            t = clock()
            result = super().snapshot()
            costs.append((clock()-t)/1e6)
            return result

        def verify(self):
            t = clock()
            result = super().verify()
            costs.append((clock()-t)/1e6)
            return result

    upstream = MockUpstream(respond)
    try:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {KEY_ENV: ""}):
            src = Path(tmp) / "src"
            src.mkdir()
            for i in range(256):
                (src / str(i)).write_bytes(b"0"*16384)
            spec = dict(goal="write six results", sourceDir=str(src), upstream=upstream.base,
                        maxSteps=20, maxTotalTokens=100000, reviewRequired=True,
                        maxReorganizations=0, controlledLocalScans=mode != "full",
                        acceptanceChecks=[{"id": "values", "command": checks}])
            counts = Counts()
            read, query, listing = counts.instrument()
            timings = {}
            with ExitStack() as stack, patch("stage_g.org_runner.CandidateScans", Observed), read, query, listing:
                for method in ["_run_plan", "_acceptance", "_review", "_finish"]:
                    observe(stack, OrgRun, method, timings)
                observe(stack, UnifiedBudget, "close", timings)
                physical = disk()
                cpu, t = time.process_time_ns(), clock()
                state = run_org(Path(tmp) / "runs", spec, seat_runner=fake_seat_factory(write), registry=REG)
                wall = (clock()-t)/1e6
                cpu = (time.process_time_ns()-cpu)/1e6
                physical = disk()-physical
            records = [a for a in state["artifacts"] if a["kind"] == "candidate_change"]
            want = [(i, hashlib.sha256(content.encode()).hexdigest(), f"s{int(i)-1}")
                    for i, content in files.items()]
            got = [(a["name"], a["sha256"], a["producerSeat"]) for a in records]
            accepted = (state["passed"] and state["reviewPassed"] and state["artifactIntegrity"]["ok"]
                        and len(state["handoffs"]) == 6 and len(upstream.requests) == 2 and got == want
                        and len(costs) == (12 if mode == "full" else 13))
            result = dict(ms=wall, cpu_ms=cpu, rss_kib=mem(), disk_bytes=physical,
                          scan_ms=sum(costs), stages_ms=timings, calls=costs, revision=state["candidateRevision"],
                          status=state["status"], accepted=int(accepted), **vars(counts))
            if not accepted:
                result.update(error=str(state["errors"] or "fixture failed"), handoffs=len(state["handoffs"]),
                              review=state["reviewPassed"], requests=len(upstream.requests))
            return result
    finally:
        upstream.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", type=int, default=5)
    p.add_argument("--child")
    args = p.parse_args()
    if args.child:
        print(json.dumps(run(args.child)))
        return
    print(json.dumps({"hardware": hardware()}), flush=True)
    errors, revision = 0, None
    modes = ["full", "batch1", "scandir"]
    for k in range(args.pairs):
        for mode in modes[::(-1 if k % 2 else 1)]:
            row = dict(pair=k, mode=mode)
            try:
                child = subprocess.run([sys.executable, __file__, "--child", mode],
                                       text=True, capture_output=True, timeout=90)
                if child.returncode:
                    raise RuntimeError(child.stderr)
                row.update(json.loads(child.stdout))
                if revision and revision != row["revision"]:
                    raise ValueError("revision mismatch")
                if row["accepted"]:
                    revision = row["revision"]
            except Exception:
                row.update(error=traceback.format_exc(), accepted=0)
            errors += 1-row["accepted"]
            print(json.dumps(row), flush=True)
    sys.exit(bool(errors))


if __name__ == "__main__":
    main()
