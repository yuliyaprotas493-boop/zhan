"""Compare Stage E branches via PYTHONPATH, using the same Rust builds."""
import json
import os
import time

from stage_e.test_batch3_core import Flow


def measure():
    case = Flow()
    try:
        case.setUp()
        case.limit = 20
        case.open()
        rows = []
        for i in range(8):
            start = time.perf_counter_ns()
            view = case.wb.submit("保存记录", request_id=f"load.{i}")
            elapsed = time.perf_counter_ns() - start
            case.assertEqual(view["status"], "awaiting_review")
            case.assertEqual(len(case.raw()), i + 1)
            rows.append(dict(ms=elapsed / 1e6, connections=len(case.core.ports["B"].target.ledger._conns),
                             descriptors=len(os.listdir("/proc/self/fd"))))
        return rows
    finally:
        case.doCleanups()


if __name__ == "__main__":
    print(json.dumps(measure()))
