"""Offline paired Workbench timings to pending review. No signatures, barriers or model calls."""
import json
from dataclasses import replace
from time import perf_counter_ns
from unittest.mock import patch

from . import execution
from .test_batch3_core import Flow


def measure(pair, width):
    case = Flow()
    try:
        case.setUp()
        case.core.delegation = replace(case.core.delegation, parallelism=width)
        case.wb.delegation = case.core.delegation
        spans = []
        invoke = execution.invoke

        def timed(*args, **kwargs):
            start = perf_counter_ns()
            result = invoke(*args, **kwargs)
            spans.append((start, perf_counter_ns()))
            return result

        with patch.object(execution, "invoke", timed):
            start = perf_counter_ns()
            meta = case.submit("team")
            elapsed = perf_counter_ns() - start
        case.assertEqual(meta["status"], "awaiting_review", meta["log"])
        case.assertEqual(len(case.raw()), 2)
        case.assertEqual(len(spans), 2)
        for name in ("left", "right"):
            case.assertEqual((case.files / name).read_text(), name)
        records = meta["delegation"]["history"]
        case.assertTrue(all(r["settled"] for r in records))
        case.assertFalse(meta["modelCalls"])
        overlap = min(x[1] for x in spans) - max(x[0] for x in spans)
        return dict(pair=pair, width=width, wall_ms=elapsed/1e6, overlap_ms=max(0, overlap)/1e6,
                    peak_worker_kib=max(r["receiver"]["peakTreeRssKb"] for r in records),
                    receipts=len(case.raw()), status=meta["status"])
    finally:
        case.doCleanups()


if __name__ == "__main__":
    for index in range(10):
        for workers in ((1, 2) if index % 2 == 0 else (2, 1)):
            print(json.dumps(measure(index, workers)), flush=True)
