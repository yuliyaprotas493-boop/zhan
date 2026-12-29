"""Offline Workbench measurement. No barriers, synthetic delays, signatures or model calls."""
import json
import time
from .test_project_host import Project, checksum


def sample(width, count, size):
    case = Project()
    try:
        case.setUp()
        jobs = case.hash_jobs(count, size)
        start = time.monotonic_ns()
        meta = case.submit(jobs, width)
        stop = time.monotonic_ns()
        case.assertEqual(meta["status"], "awaiting_review", meta["log"])
        case.assertFalse(meta["modelCalls"])
        records = meta["delegation"]["history"]
        case.assertEqual(len(records), count)
        case.assertEqual(len(set(r["invocation_id"] for r in records)), count)
        spans = []
        for rec in records:
            case.assertTrue(rec["settled"])
            case.assertEqual(rec["phase"], "awaiting_review")
            a, b = rec["runtimeIntervalNs"]
            # Rust durationMs truncates its monotonic elapsed time to integer ms.
            # Any such interval contained in [a,b] contains [b-duration,a+duration].
            d = rec["receiver"]["durationMs"] * 1_000_000
            spans.append((a-start, b-start, d))
        for job in jobs:
            case.assertEqual(checksum((case.files / job["output"]).read_bytes()), job["expected_sha256"])
        events = sorted((t, delta) for a,b,d in spans if b-d < a+d
                        for t,delta in ((b-d,1),(a+d,-1)))
        active = peak = overlap = last = 0
        for t, delta in events:
            if active >= 2:
                overlap += t-last
            active += delta
            peak = max(peak, active)
            last = t
        return dict(width=width, files=count, bytes_each=size, wall_ms=(stop-start)/1e6,
                    peak_min=peak, overlap_min_ms=overlap/1e6, intervals_ns=spans,
                    receipts=len(records), status=meta["status"])
    finally:
        case.doCleanups()


if __name__ == "__main__":
    for _ in range(10):
        print(json.dumps(sample(2, 2, 12 << 20)), flush=True)
    for w in (1, 2, 4, 8, 16, 24, 31):
        print(json.dumps(sample(w, max(16, w), 12 << 20)), flush=True)
