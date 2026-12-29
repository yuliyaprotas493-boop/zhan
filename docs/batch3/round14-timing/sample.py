"""Run two real file jobs with serial and parallel admission. No sleeps or barriers."""
import json
import os
from pathlib import Path

from stage_e import planner

release = Path(os.environ["CARGO_TARGET_DIR"]).resolve() / "release"
planner.KERNEL_BIN = release / "genkernel"
planner.RUNTIME_BIN = release / "gen-runtime"
from stage_e.test_project_host import Project, checksum


def sample(width, size=12 << 20):
    case = Project()
    try:
        case.setUp()
        jobs = case.hash_jobs(2, size)
        meta = case.submit(jobs, width)
        case.assertEqual(meta["status"], "awaiting_review")
        case.assertFalse(meta["modelCalls"])
        records = meta["delegation"]["history"]
        case.assertEqual(len(records), 2)
        receipts = {p.stem: json.loads(p.read_bytes()) for p in case.raw()}
        case.assertEqual(len(receipts), 2)
        rows = []
        for job in jobs:
            case.assertEqual(checksum((case.files / job["output"]).read_bytes()), job["expected_sha256"])
        for rec in records:
            case.assertTrue(rec["settled"])
            receipt = receipts.pop(rec["invocation_id"])
            case.assertEqual(receipt["invocationId"], rec["invocation_id"])
            case.assertEqual(receipt["capabilityId"], "fn.sha256")
            case.assertEqual(receipt["status"], "succeeded")
            case.assertFalse(receipt.get("replayed"))
            t = receipt["builtinTiming"]
            case.assertEqual(t["clock"], "CLOCK_MONOTONIC")
            case.assertRegex(t["scope"], "^[0-9a-f]{64}$")
            a, b = rec["runtimeIntervalNs"]
            recv, start, end, finish = (int(t[k]) for k in ("receivedNs", "startedNs", "endedNs", "finishedNs"))
            case.assertTrue(a <= recv <= start < end <= finish <= b)
            rows.append(dict(t, outerNs=[a, b]))
        case.assertEqual(rows[0]["scope"], rows[1]["scope"])
        case.assertNotEqual(rows[0]["runtimePid"], rows[1]["runtimePid"])
        overlap = min(int(t["endedNs"]) for t in rows) - max(int(t["startedNs"]) for t in rows)
        if width == 1:
            case.assertLessEqual(overlap, 0)
        return dict(width=width, bytesEach=size, spans=rows, overlapNs=max(0, overlap))
    finally:
        case.doCleanups()


if __name__ == "__main__":
    for width in (1, 2, 2, 2):
        print(json.dumps(sample(width), separators=(",", ":")), flush=True)
