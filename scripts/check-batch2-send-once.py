"""Independent budget gate. Only disposable SQLite state, no real sending."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from miniswe_adapter.budget_ledger import BudgetLedger


def main():
    with tempfile.TemporaryDirectory() as root:
        ledger = BudgetLedger(Path(root), token_cap=100)
        if not hasattr(ledger, "mark_dispatched"):
            print(json.dumps({"state": "not_connected"}))
            return 2
        ok, _ = ledger.reserve(5, 100, invocation="attempt1", request_hash="a"*64)
        if not ok:
            raise RuntimeError("test reservation failed")
        barrier = threading.Barrier(2)

        def mark(_):
            barrier.wait(timeout=5)
            return ledger.mark_dispatched("attempt1").get("ok") is True

        with ThreadPoolExecutor(2) as pool:
            wins = sum(pool.map(mark, range(2)))
        print(json.dumps({"threads": 2, "sendGrants": wins, "expected": 1, "externalCalls": 0}))
        return 0 if wins == 1 else 1


if __name__ == "__main__":
    sys.exit(main())
