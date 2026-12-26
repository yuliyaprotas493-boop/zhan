"""Local-only token accounting and proxy integration checks."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import urllib.request

from miniswe_adapter.budget_ledger import BudgetLedger
from miniswe_adapter.budget_proxy import BudgetProxy
from stage_g.budget import UnifiedBudget, _Control
from stage_g.tests.mock_upstream import MockUpstream, chat_reply


class BudgetIdentity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_crash_before_response_then_verified_receipt(self):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        subprocess.run([sys.executable, "-c", """
import sys, os
from miniswe_adapter.budget_ledger import BudgetLedger
ledger = BudgetLedger(sys.argv[1], seed_spent=5)
assert ledger.reserve(80, 100, invocation='crash')[0]
os._exit(0)
""", str(self.root)], check=True, env=env)
        ledger = BudgetLedger(self.root, token_cap=500)
        self.assertEqual(ledger.recover()["chargedTokens"], 80)
        self.assertEqual(ledger.recover()["chargedTokens"], 0)
        self.assertEqual(ledger.snapshot()["pendingTokens"], 80)
        self.assertFalse(ledger.reserve(16, 500)[0])
        lid = ledger.lookup("crash")["lease_id"]
        self.assertTrue(ledger.settle(lid, {"total_tokens": 20}, True, receipt_id="bill")["settled"])
        self.assertEqual(ledger.snapshot()["spent"], 25)
        self.assertEqual(ledger.snapshot()["pendingTokens"], 0)
        self.assertTrue(ledger.reserve(75, 500)[0])

    def test_concurrent_reserve_duplicate_and_conflicting_receipts(self):
        ledger = BudgetLedger(self.root)
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: ledger.reserve(50, 100, invocation="a"), range(12)))
        self.assertEqual(sum(ok for ok, info in results), 1)
        lid = ledger.lookup("a")["lease_id"]
        self.assertEqual(ledger.reserve(49, 100, invocation="a")[1]["reason"], "invocation_conflict")
        for total in (None, True, -1, 3.1):
            ledger.settle(lid, {"total_tokens": total}, True)
        self.assertEqual(ledger.snapshot()["pendingTokens"], 50)
        for _ in range(3):
            ledger.settle(lid, {"total_tokens": 35}, True, receipt_id="b", cost=0.01)
        self.assertEqual(ledger.snapshot()["knownCostUsd"], 0.01)
        self.assertEqual(ledger.snapshot()["spent"], 35)
        self.assertEqual(ledger.snapshot()["settled"], 1)
        self.assertEqual(ledger.snapshot()["unknownUsage"], 0)
        self.assertEqual(ledger.settle(lid, {"total_tokens": 3}, True, receipt_id="b")["reason"], "receipt_conflict")
        self.assertEqual(ledger.snapshot()["spent"], 35)
        self.assertFalse(BudgetLedger(self.root).reserve(1, 100)[0])

    def test_bill_cannot_settle_two_invocations(self):
        ledger = BudgetLedger(self.root)
        for key in ("a", "b"):
            _, entry = ledger.reserve(40, 100, invocation=key)
            ledger.settle(entry["leaseId"], {"total_tokens": 10}, True, receipt_id="bill")
        self.assertEqual(ledger.snapshot()["verifiedTokens"], 10)
        self.assertEqual(ledger.snapshot()["pendingTokens"], 40)
        self.assertEqual(ledger.snapshot()["conflicts"], 1)

    def test_hard_cost_limit_and_malformed_bounds_block_before_send(self):
        control = _Control(self.root, 10000)
        for limit in (5, None):
            proxy = BudgetProxy(control, "http://127.0.0.1", lambda: "", cost_cap_usd=limit).start()
            try:
                for body in ({"max_tokens": -1}, {"max_tokens": 10, "n": 2},
                             {"max_tokens": 10, "max_output_tokens": 20}, {"max_tokens": 10}):
                    self.assertFalse(proxy.reserve(body)[0])
                self.assertEqual(proxy.ledger.snapshot()["calls"], 0)
            finally:
                proxy.stop()

    def test_nested_proxy_import_and_restart(self):
        up = MockUpstream(lambda body, n: chat_reply("{}", 20, 10))
        self.addCleanup(up.close)
        budget = UnifiedBudget(self.root, max_total_tokens=900, max_steps=2, upstream=up.base)
        seat = _Control(self.root / "seat", 900)
        seat.state_path = seat.run_dir / "adapter-state.json"
        proxy = BudgetProxy(seat, budget.base_url, lambda: "").start()
        try:
            req = urllib.request.Request(proxy.base_url + "/chat/completions",
                                         data=json.dumps({"messages": [], "max_tokens": 100}).encode(),
                                         headers={"X-Budget-Invocation": "worker-1"})
            with urllib.request.urlopen(req, timeout=5) as r:
                self.assertEqual(r.status, 200)
            for _ in range(2):
                budget.record_seat_calls("one", "worker", seat.run_dir, "mock")
                budget._import_shared_events("one", "worker", "mock")
            self.assertEqual(budget.summary()["stepsUsed"], 1)
            self.assertEqual(budget.summary()["ledgerSpentTokens"], 30)
            self.assertEqual(budget.summary()["calls"][0]["invocation"], "worker-1")
        finally:
            proxy.stop()
            budget.close()
        budget = UnifiedBudget(self.root, max_total_tokens=9000, max_steps=8, upstream=up.base)
        self.addCleanup(budget.close)
        self.assertEqual(budget.remaining_steps(), 1)
        self.assertEqual(budget.remaining_tokens(), 870)
        self.assertFalse(budget.chat("planner", "mock", [], max_tokens=100, invocation="worker-1")["ok"])
        self.assertEqual(len(up.requests), 1)

    def test_known_cost_reconciliation_preserves_existing_cost(self):
        control = _Control(self.root, 1000)
        control.state["knownCostUsd"] = 0.5
        proxy = BudgetProxy(control, "http://127.0.0.1", lambda: "", require_known_cost=True).start()
        self.addCleanup(proxy.stop)
        body = {"max_tokens": 20}
        ok, entry = proxy.reserve(body)
        self.assertTrue(ok)
        proxy.release(entry["reservedTokens"], {"total_tokens": 12}, None, entry["leaseId"])
        self.assertFalse(proxy.reserve(body)[0])
        for _ in range(2):
            proxy.release(entry["reservedTokens"], {"total_tokens": 12}, 0.25, entry["leaseId"])
        self.assertEqual(control.state["knownCostUsd"], 0.75)
        self.assertEqual(proxy.ledger.snapshot()["spent"], 12)
        self.assertTrue(proxy.reserve(body)[0])

    def test_late_receipt_updates_summary_without_another_step(self):
        up = MockUpstream(lambda body, n: (500, {}))
        self.addCleanup(up.close)
        budget = UnifiedBudget(self.root, max_total_tokens=900, max_steps=1, upstream=up.base)
        self.addCleanup(budget.close)
        result = budget.chat("planner", "mock", [], max_tokens=100, invocation="late")
        self.assertFalse(result["ok"])
        self.assertGreater(budget.summary()["pendingTokens"], 0)
        budget.proxy.ledger.settle(result["receipt"]["leaseId"], {"total_tokens": 3}, True, receipt_id="late-bill")
        self.assertEqual(budget.summary()["ledgerSpentTokens"], 3)
        self.assertEqual(budget.summary()["ledgerUnknownUsageCalls"], 0)
        self.assertEqual(budget.remaining_steps(), 0)
        self.assertEqual(len(up.requests), 1)
