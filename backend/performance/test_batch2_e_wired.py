#!/usr/bin/env python3
"""Replay existing local-only tests with the opt-in factories inside this test process."""
import sys
import unittest
from unittest.mock import patch

from performance.fresh_tree import fresh_hashes, fresh_revision
from performance.wakeup_proxy import WakeBudgetProxy


if __name__ == "__main__":
    names = ["miniswe_adapter.test_budget_identity", "stage_g.tests.test_admission",
             "stage_g.tests.test_stage_g.OrgFlow", "stage_g.tests.test_stage_g.BudgetAndArtifacts",
             "stage_g.tests.test_scan"]
    with patch("stage_g.budget.BudgetProxy", WakeBudgetProxy), \
            patch("miniswe_adapter.test_budget_identity.BudgetProxy", WakeBudgetProxy), \
            patch("stage_g.org_runner.tree_hashes", fresh_hashes), \
            patch("stage_g.org_runner.candidate_revision", fresh_revision):
        result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(names))
    sys.exit(not result.wasSuccessful())
