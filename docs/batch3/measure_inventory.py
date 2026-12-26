"""Exercise the project inventory host with a real temporary tree, no signatures."""
import json
import time

from stage_e.test_project_host import Project


def sample(n, width):
    case = Project()
    try:
        case.setUp()
        case.inventory(n, width)
        calls = []

        def pending(key, bundle):
            calls.append(key["unit_id"])

        case.core.review_for = pending
        start = time.monotonic()
        view = case.core.submit(case.ref, request_id="inventory")
        elapsed = time.monotonic() - start
        meta = case.wb.meta(view["id"])
        case.assertEqual(meta["status"], "awaiting_review", meta["log"])
        case.assertEqual(len(case.raw()), n)
        case.assertEqual(len(meta["delegation"]["stations"]), width + 1)
        case.assertCountEqual(calls, [f"file-{i+1}" for i in range(n)])
        return dict(files=n, workers=width, elapsed_s=elapsed, receipts=len(case.raw()),
                    review_queries=len(calls), status=meta["status"])
    finally:
        case.doCleanups()


if __name__ == "__main__":
    for files in (40, 99):
        print(json.dumps(sample(files, 8)), flush=True)
