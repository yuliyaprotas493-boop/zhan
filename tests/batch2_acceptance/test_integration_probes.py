"""Batch 2 integration defect regression probes (separate from frozen 18-case holdout suite).

Do NOT modify tests/batch2_acceptance/test_holdout_suite.py.
These probes permanently gate defects intercepted on B (69d246fd) and D (03431382):
- B: concurrent mark_dispatched() on a single reservation must grant send eligibility to AT MOST 1 caller.
- D: evaluate() must reject missing reviewer identity, empty workers, wrong goal_version, and empty evidence ref.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import threading
import unittest

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class Batch2IntegrationDefectProbes(unittest.TestCase):
    def test_b_mark_dispatched_is_atomic_single_grant(self):
        from miniswe_adapter.budget_ledger import BudgetLedger

        with tempfile.TemporaryDirectory() as root:
            ledger = BudgetLedger(Path(root), token_cap=100)
            if not hasattr(ledger, "mark_dispatched"):
                self.skipTest("尚未接通: 当前分支无 BudgetLedger.mark_dispatched")
            ok, _ = ledger.reserve(5, 100, invocation="b2-probe-inv1", request_hash="a" * 64)
            self.assertTrue(ok)
            barrier = threading.Barrier(2)

            def attempt(_):
                barrier.wait(timeout=5)
                return ledger.mark_dispatched("b2-probe-inv1").get("ok") is True

            with ThreadPoolExecutor(2) as pool:
                grants = sum(pool.map(attempt, range(2)))
            self.assertEqual(grants, 1, f"duplicate send grant detected: {grants} != 1")

    def test_d_evaluate_rejects_empty_identity_wrong_version_empty_ref_and_empty_workers(self):
        try:
            from verification import Candidate, Evidence, GoalVersion, Review, evaluate
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 verification 模块")
        goal = GoalVersion(2, {"c": {"text": "check", "constraints": []}})
        cand = Candidate("fixture", 2, {"a": "a" * 64}, workers=({"member": "one", "instance": "i", "family": "X"},))
        ev = Evidence("c", "test", "test-ref", cand.digest, True)
        rev = Review({"member": "two", "instance": "j", "family": "Y"}, 2, cand.digest, ("c",), goal.clause_hashes)

        self.assertTrue(evaluate(goal, cand, [ev], rev)["deliverable"])
        self.assertFalse(evaluate(goal, cand, [ev], None)["deliverable"])
        self.assertFalse(evaluate(goal, cand, [ev], replace(rev, reviewer={}))["deliverable"], "empty reviewer must fail")
        self.assertFalse(evaluate(goal, replace(cand, goal_version=1), [ev], rev)["deliverable"], "wrong candidate goal_version must fail")
        self.assertFalse(evaluate(goal, cand, [replace(ev, ref="")], rev)["deliverable"], "empty evidence ref must fail")
        self.assertFalse(evaluate(goal, replace(cand, workers=()), [ev], rev)["deliverable"], "empty workers must fail")


if __name__ == "__main__":
    unittest.main(verbosity=2)
