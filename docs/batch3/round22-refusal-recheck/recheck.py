"""Offline project, Rust and V9 observation. Use only newly created disposable data."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "backend"))
import stage_e

# Child process only. Load the older production path from the local git object,
# keeping the new test harness and the same Rust executable.
if sys.argv[1:2] == ["previous"]:
    stage_e.__path__.insert(0, sys.argv[2])

from stage_e import test_resource_refusal as fixture
from stage_e.member_activity import member_activity
from stage_e.project_intent import HANDOVER
from stage_e.reconcile import recover_after_restart


def observe(t, name):
    meta = t.wb.meta(t.gid)
    view = t.host.view(t.gid)
    folder = t.wb.gdir(t.gid)
    events = [json.loads(x) for x in (folder / "events.jsonl").read_text().splitlines()]
    archive = folder / "continuity"
    capsule = json.loads((archive / "capsules" / json.loads((archive / "HEAD").read_bytes())["capsule"]).read_bytes())
    rendered = json.loads(subprocess.check_output(
        ["node", HERE / "detail.cjs"], cwd=ROOT, text=True, timeout=20,
        input=json.dumps(dict(workspaces=t.wb.list_goals(), view=view))))
    assert not view["projectDelivery"]["accepted"] and not view["projectDelivery"]["verified"]
    assert not view["deliverable"]["present"] and not meta["modelCalls"]
    rows = []
    for rec in meta["delegation"]["history"]:
        inv = rec["invocation_id"]
        phases = [e["kind"] for e in events if e.get("invocationId") == inv]
        profile = member_activity(t.host, rec["member_id"])
        task, = profile["current"] + profile["history"]
        bill = t.budget(rec)
        amount = bill["usage"][0]["amount"] if bill["usage"] else None
        result = rec["receiver"]
        status = result["status"]
        if status == "succeeded":
            assert "delegated_started" in phases and "delegated_executed" in phases
            assert bill["state"] == "settled" and amount == 1
        else:
            assert "delegated_started" not in phases and "delegated_executed" not in phases
            if status == "failed":
                t.assert_rejected(rec)
                proof = t.host.resolve(t.host.resolve(result["refusalReceipt"])["raw"]["refusal_ref"])
                refusal = json.loads(proof["stdout"])
                assert refusal["invocationId"] == inv and refusal["status"] == "resource_rejected"
                assert "builtinTiming" not in refusal and "delegated_failed" in phases
                if name == "process_limit":
                    assert refusal["reason"].startswith("process count ") and refusal["reason"].endswith("> limit 0")
                else:
                    assert refusal["reason"] == "concurrent executions 0 >= limit 0"
            else:
                assert status == "unknown" and "delegated_unknown" in phases
                assert bill["state"] == "held" and amount is None
        assert task["receipts"] == int(status == "succeeded") and task["steps"] == amount
        rows.append(dict(result=status, events=phases, budget=bill["state"], steps=amount,
                         memberReceipts=task["receipts"], memberSteps=task["steps"]))
    success = sum(r["result"] == "succeeded" for r in rows)
    raw = len(list(t.host.root.glob("units/*/runtime/receipts/*.json")))
    assert len(capsule["calls"]) == raw == success
    if meta["status"] == "needs_reconcile":
        assert not view["cost"]["known"] and "费用未知" in rendered[1]
    else:
        assert meta["status"] == "blocked" and "本机资源不足" in rendered[1]
        assert view["executionFacts"]["receiptCount"] == raw == view["runtime"]["receiptCount"]
        assert ("未开工" in rendered[1]) == (not success)
    prior = meta["attempts"].copy()
    prior_calls = len(t.invocations)
    t.host.close()
    t.open()
    recover_after_restart(t.wb)
    t.host.auto_flow.tick()
    assert t.host.submit_text(HANDOVER, request_id="queue")["id"] == t.gid
    t.host.auto_flow.tick()
    again = t.wb.meta(t.gid)
    assert again["attempts"] == prior and again["status"] == meta["status"]
    assert len(t.invocations) == prior_calls
    if name == "upgrade":
        assert prior_calls == 0 and again["status"] == "needs_reconcile"
    assert [t.budget(r)["state"] for r in again["delegation"]["history"]] == [r["budget"] for r in rows]
    return dict(case=name, status=meta["status"], records=sorted(rows,key=lambda r:r["result"]),
                runtimeFiles=raw, capsuleCalls=len(capsule["calls"]), detailCount=view["executionFacts"]["receiptCount"],
                detail=rendered[1], redispatched=len(t.invocations)-prior_calls)


def run(name, base):
    previous = name == "upgrade"
    if previous:
        old = base / "old"
        old.mkdir()
        for module in ("batch2_local", "batch3_core", "development", "development_view", "execution",
                       "handoff", "ledger", "member_activity", "orchestrator", "org_bridge",
                       "project_acceptance", "request_identity", "views"):
            path = f"backend/stage_e/{module}.py"
            (old / (module + ".py")).write_bytes(subprocess.check_output(
                ["git", "show", "cab18fd:" + path], cwd=ROOT))
        subprocess.run([sys.executable, "-IB", __file__, "previous", old, base], check=True, timeout=30)
    t = fixture.ResourceRefusal()
    if previous:
        # The child has already created a project. Point the new harness at the
        # unchanged work/data directories without touching the sealed source.
        t.setUp()
        t.root, t.src = base/"work", base/"project"
        os.environ["GENAI_SPANS_DB"] = str(base/"spans.sqlite3")
    else:
        with patch.object(fixture, "TemporaryDirectory", lambda: nullcontext(base)):
            t.setUp()
    try:
        if previous:
            t.open()
            t.gid = t.wb.list_goals()[0]["id"]
        elif name == "process_limit":
            invoke = subprocess.run

            def limit(args, *a, **kw):
                if list(args[:2]) == [str(fixture.execution.RUNTIME_BIN), "invoke"]:
                    args = [*args, "--max-processes", "0"]
                return invoke(args, *a, **kw)

            with patch.object(subprocess, "run", limit):
                t.queue("allow")
        elif name == "mixed":
            (t.src / "two").write_text("second")
            t.queue("allow", "deny")
        else:
            t.queue("lost" if name == "lost" else "deny")
        if name == "previous":
            rec, = t.wb.meta(t.gid)["delegation"]["history"]
            assert t.invocations == [(rec["invocation_id"], 5, "resource_rejected")]
            assert rec["receiver"]["status"] == "unknown" and t.budget(rec)["state"] == "held"
            return
        return observe(t, name)
    finally:
        t.doCleanups()


if __name__ == "__main__":
    if sys.argv[1:2] == ["previous"]:
        run("previous", Path(sys.argv[3]))
    else:
        report = []
        for name in ("process_limit", "concurrency_limit", "mixed", "lost", "upgrade"):
            with TemporaryDirectory() as tmp:
                report.append(run(name, Path(tmp)))
        print(json.dumps(report, indent=2, ensure_ascii=False))
