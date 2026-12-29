"""Additional six-seat fixture. All eight calls traverse the loopback shared proxy.

Each deterministic worker has its own nested proxy and ledger, just as in
the adapter. The workers here are functions. No model or external service.
"""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import tempfile
import urllib.request
from unittest.mock import patch

from performance.measure import CandidateScans, Counts, clock, disk, mem
from stage_g.budget import _Control, UnifiedBudget
from stage_g.org_runner import OrgRun
from stage_g.registry import KEY_ENV
from stage_g.tests.test_stage_g import MockUpstream, REG, chat_reply, seat


def nested(runner, factory, observe, workers):
    files = {str(i): f"result {i}\n" for i in range(1, 7)}
    seats = [seat(f"s{i}", share=.15, deps=[f"s{i-1}"] if i else []) for i in range(6)]
    plan = dict(mode="team", rationale="offline", reviewer={"model": "glm-5.3-flash"}, seats=seats)
    checks = " && ".join(f'grep -qx "result {i}" {i}' for i in files)

    def respond(body, n):
        if n == 1:
            return chat_reply(json.dumps(plan), model=body["model"])
        if 2 <= n <= 7:
            return chat_reply(files[str(n-1)], model=body["model"])
        prompt = json.loads(body["messages"][-1]["content"])
        expected = [f"--- {name}\n{content}" for name, content in files.items()]
        passed = (n == 8 and body["model"] == plan["reviewer"]["model"]
                  and prompt["hostAcceptance"]["passed"] and prompt["changedFileContents"] == expected)
        return chat_reply(json.dumps({"verdict": "pass" if passed else "fail"}), model=body["model"])

    work, writes = [], []

    def worker(folder, candidate, task, *, model, shared_proxy_base, max_tokens, max_steps):
        i = len(workers)+1
        ctl = _Control(folder, max_tokens)
        ctl.state_path = folder / "adapter-state.json"
        proxy = factory(ctl, shared_proxy_base, lambda: "", step_cap=max_steps).start()
        begin = clock()
        invocation = f"worker-{i}"
        try:
            body = dict(model=model, messages=[dict(role="user", content=task)], max_tokens=100)
            req = urllib.request.Request(proxy.base_url+"/chat/completions", json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "X-Budget-Invocation": invocation})
            with urllib.request.urlopen(req, timeout=10) as response:
                content = json.load(response)["choices"][0]["message"]["content"]
            if content != files[str(i)]:
                raise ValueError("wrong seat response")
            write = clock()
            (candidate / str(i)).write_text(content)
            end = clock()
            writes.append((end-write)/1e6)
            work.append((end-begin)/1e6)
        finally:
            start = clock()
            proxy.stop()
            workers.append((invocation, proxy, (clock()-start)/1e6))
        return dict(returncode=0, exitStatus="Submitted")

    timings, scans = {}, []

    class Observed(CandidateScans):
        def snapshot(self):
            start = clock()
            result = super().snapshot()
            scans.append((clock()-start)/1e6)
            return result

        def verify(self):
            start = clock()
            result = super().verify()
            scans.append((clock()-start)/1e6)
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
                        maxReorganizations=0, controlledLocalScans=True,
                        acceptanceChecks=[{"id": "values", "command": checks}])
            counts = Counts()
            read, query, listing = counts.instrument()
            with ExitStack() as stack, patch("stage_g.org_runner.CandidateScans", Observed), read, query, listing:
                for method in ["_run_plan", "_acceptance", "_review", "_finish"]:
                    observe(stack, OrgRun, method, timings)
                observe(stack, UnifiedBudget, "close", timings)
                physical, start = disk(), clock()
                state = runner(Path(tmp) / "runs", spec, seat_runner=worker, registry=REG)
                wall = (clock()-start)/1e6
                physical = disk()-physical
            want = [(i, hashlib.sha256(content.encode()).hexdigest(), f"s{int(i)-1}")
                    for i, content in files.items()]
            got = [(r["name"], r["sha256"], r["producerSeat"]) for r in state["artifacts"]
                   if r["kind"] == "candidate_change"]
            if not (state["passed"] and state["reviewPassed"] and state["artifactIntegrity"]["ok"]
                    and len(upstream.requests) == 8 and got == want and len(scans) == 13):
                raise ValueError(f"nested execution failed: {state['status']} {state['errors']}")
            return dict(ms=wall, rss_kib=mem(), disk_bytes=physical, scan_ms=sum(scans),
                        construction_ms=sum(work), file_write_ms=sum(writes),
                        stages_ms=timings, calls=scans, revision=state["candidateRevision"],
                        worker_close_ms=[w[2] for w in workers], status=state["status"],
                        accepted=1, **vars(counts))
    finally:
        upstream.close()
