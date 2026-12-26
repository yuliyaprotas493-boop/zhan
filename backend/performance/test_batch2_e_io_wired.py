"""Opt-in process only. Keep independent reference BudgetLedger readers unpatched."""
from contextlib import ExitStack
import sys
import unittest
from unittest.mock import patch

from performance.fresh_tree import fresh_hashes, fresh_revision
from performance.session_ledger import SessionLedger, SessionProxy, VersionLedger


def replay(ledger):
    print("ledger", ledger.__name__, file=sys.stderr)
    names = ["miniswe_adapter.test_budget_identity", "stage_g.tests.test_admission",
             "stage_g.tests.test_stage_g.OrgFlow", "stage_g.tests.test_stage_g.BudgetAndArtifacts",
             "stage_g.tests.test_scan", "performance.test_batch2_e_close"]
    with ExitStack() as stack:
        for name, value in [
            ("miniswe_adapter.budget_proxy.BudgetLedger", ledger),
            ("stage_g.budget.BudgetProxy", SessionProxy),
            ("miniswe_adapter.test_budget_identity.BudgetProxy", SessionProxy),
            ("performance.test_batch2_e_close.WakeBudgetProxy", SessionProxy),
            ("stage_g.org_runner.tree_hashes", fresh_hashes),
            ("stage_g.org_runner.candidate_revision", fresh_revision),
        ]:
            stack.enter_context(patch(name, value))
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    sys.exit(not all([replay(SessionLedger), replay(VersionLedger)]))
