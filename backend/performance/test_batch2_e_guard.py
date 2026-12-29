"""Host-side post-close invariant checks. The hook lives only in this process."""
from copy import deepcopy
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from performance.close_check import check_close
from performance.wakeup_proxy import DrainError, WakeBudgetProxy
from stage_g.budget import _Control


class CloseCheck(unittest.TestCase):
    def test_no_summary_can_override_unclosed_or_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = WakeBudgetProxy(_Control(Path(tmp), 500), "http://127.0.0.1", lambda: "", step_cap=1).start()
            try:
                with self.assertRaisesRegex(DrainError, "missing final"):
                    check_close(p, {})
                self.assertTrue(p.reserve({"max_tokens": 8})[0])
            finally:
                p.stop()
            with self.assertRaisesRegex(DrainError, "unresolved"):
                check_close(p, {})

    def test_actual_six_seat_summary_and_independent_mismatches(self):
        script = Path(__file__).resolve().parents[2] / "scripts" / "benchmark-batch2-e-close.py"
        fixture = runpy.run_path(str(script))
        run, original = fixture["run"], fixture["audit"]

        def validate(state, shared, workers, count):
            summary = state["budget"]
            local = [p for _, p, _ in workers]
            check_close(shared, summary, local)
            if local:
                with self.assertRaisesRegex(DrainError, "missing or inconsistent worker"):
                    check_close(shared, summary, local[:-1])
                with self.assertRaisesRegex(DrainError, "duplicate invocation"):
                    check_close(shared, summary, [*local, local[-1]])
            for field in ("ledgerSpentTokens", "stepsUsed", "verifiedTokens", "remainingTokens"):
                with self.assertRaisesRegex(DrainError, "summary"):
                    check_close(shared, dict(summary, **{field: summary[field]+1}), local)
            invalid = deepcopy(summary)
            invalid["calls"][0]["receiptId"] = "other"
            with self.assertRaisesRegex(DrainError, "inconsistent shared"):
                check_close(shared, invalid, local)
            with self.assertRaisesRegex(DrainError, "unattributed"):
                check_close(shared, dict(summary, calls=summary["calls"][:-1]), local)
            with self.assertRaisesRegex(DrainError, "inconsistent shared"):
                check_close(shared, dict(summary, calls=summary["calls"]*2), local)
            return original(state, shared, workers, count)

        with patch.dict(run.__globals__, audit=validate):
            for mode, nested in [("wake", False), ("walk", True)]:
                with self.subTest(mode=mode):
                    result = run(mode, False, nested)
                    self.assertEqual(result["accepted"], 1, result)
