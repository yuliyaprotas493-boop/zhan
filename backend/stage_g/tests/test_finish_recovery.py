"""A failed drain must leave a durable refusal even if the candidate passed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from performance.lifecycle import DrainError
from stage_g.budget import UnifiedBudget
from stage_g.org_runner import OrgRun, candidate_revision


class FinishRecovery(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        src = root / "source"
        src.mkdir()
        self.run_org = OrgRun(root / "runs", dict(goal="offline", arm="solo", sourceDir=str(src)),
                              registry={"models": []})
        self.budget = UnifiedBudget(self.run_org.dir, max_total_tokens=50000, max_steps=5,
                                    upstream="http://127.0.0.1:1/v1")

    def exercise(self, error):
        run = self.run_org
        def accepted(candidate, base):
            row = dict(passed=True, candidateRevision=candidate_revision(candidate))
            run.state["acceptance"].append(row)
            run.save()
            return row

        with patch("stage_g.org_runner.UnifiedBudget", return_value=self.budget), \
                patch.object(run, "_run_plan", return_value=dict(genorgAdmitted=True, seats=[])), \
                patch.object(run, "_acceptance", side_effect=accepted), \
                patch.object(self.budget, "close", wraps=self.budget.close) as close:
            with self.assertRaises(error):
                run.execute()
        saved = json.loads((run.dir / "org.json").read_text())
        self.assertTrue(saved["acceptance"][-1]["passed"])
        self.assertIs(saved["passed"], False)
        self.assertEqual(saved["status"], "error")
        self.assertIn("budget reconciliation required", saved["errors"])
        self.assertNotIn("budget", saved)
        close.assert_called_once()
        self.assertFalse(self.budget.proxy.thread.is_alive())
        self.assertFalse(self.budget.proxy.ledger._conns)

    def test_handler_fault(self):
        self.budget.proxy._fault.set()
        self.exercise(DrainError)

    def test_summary_read_failed(self):
        with patch.object(self.budget, "summary", side_effect=OSError("offline read failure")) as summary:
            self.exercise(OSError)
        summary.assert_called_once()
