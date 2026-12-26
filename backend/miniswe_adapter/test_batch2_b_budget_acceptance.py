"""Batch 2-B mandatory 12-scenario budget acceptance suite (local MockProvider + temp SQLite)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from miniswe_adapter.budget_ledger import BudgetLedger, DB_NAME
from miniswe_adapter.budget_proxy import BudgetProxy
from miniswe_adapter.test_batch2_b_mock_provider import MockProvider, post_proxy, report_metrics
from stage_g.budget import UnifiedBudget, _Control


class Batch2BBudgetAcceptance(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_01_same_call_concurrent_reserve(self):
        provider = MockProvider("ok", tokens=60, cost_usd=0.02)
        self.addCleanup(provider.close)
        ctrl = _Control(self.root, 1000)
        proxy = BudgetProxy(ctrl, provider.base_url, lambda: "k", prompt_estimator=lambda _: 40).start()
        self.addCleanup(proxy.stop)
        body = {"model": "m", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 60}
        with ThreadPoolExecutor(8) as ex:
            results = list(ex.map(
                lambda _: post_proxy(proxy.base_url, body, {"X-Budget-Invocation": "inv-concurrent-1"}),
                range(12),
            ))
        statuses = [s for s, _ in results]
        self.assertEqual(statuses.count(200), 1)
        self.assertEqual(statuses.count(403), 11)
        self.assertEqual(provider.calls, 1)
        snap = proxy.ledger.snapshot()
        self.assertEqual(snap["verifiedTokens"], 60)
        self.assertEqual(snap["remainingTokens"], 940)
        self.assertEqual(snap["pendingCalls"], 0)
        report_metrics("01_same_call_concurrent_reserve", snap, provider.calls)

    def test_02_crash_after_reserve(self):
        provider = MockProvider("ok", tokens=50)
        self.addCleanup(provider.close)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        subprocess.run([sys.executable, "-c", """
import os, sys
from miniswe_adapter.budget_ledger import BudgetLedger
led = BudgetLedger(sys.argv[1], token_cap=500)
ok, _ = led.reserve(120, 500, invocation='inv-crash-reserve')
assert ok
os._exit(0)
""", str(self.root)], check=True, env=env)
        led = BudgetLedger(self.root, token_cap=500)
        self.addCleanup(led.close)
        rec = led.recover()
        self.assertEqual(rec["chargedTokens"], 120)
        snap = led.snapshot()
        self.assertEqual(snap["remainingTokens"], 380)
        self.assertEqual(snap["pendingCalls"], 1)
        self.assertEqual(snap["verifiedTokens"], 0)
        self.assertEqual(provider.calls, 0)
        report_metrics("02_crash_after_reserve", snap, provider.calls)

    def test_03_disconnect_after_send(self):
        provider = MockProvider("drop_after_receive")
        self.addCleanup(provider.close)
        ctrl = _Control(self.root, 600)
        proxy = BudgetProxy(ctrl, provider.base_url, lambda: "k", prompt_estimator=lambda _: 50).start()
        self.addCleanup(proxy.stop)
        status, _ = post_proxy(
            proxy.base_url,
            {"model": "m", "messages": [{"role": "user", "content": "drop"}], "max_tokens": 100},
            {"X-Budget-Invocation": "inv-disconnect-1"},
        )
        self.assertEqual(status, 599)
        self.assertEqual(provider.calls, 1)
        snap = proxy.ledger.snapshot()
        self.assertEqual(snap["remainingTokens"], 450)
        self.assertEqual(snap["activeReserved"], 0)
        self.assertEqual(snap["verifiedTokens"], 0)
        self.assertEqual(snap["pendingCalls"], 1)
        report_metrics("03_disconnect_after_send", snap, provider.calls)

    def test_04_receipt_received_crash_before_settle(self):
        provider = MockProvider("ok", tokens=70, receipt_id="rcpt-crash-settle", cost_usd=0.03)
        self.addCleanup(provider.close)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        receipt_file = self.root / "saved-receipt.json"
        subprocess.run([sys.executable, "-c", """
import os, sys, urllib.request
from miniswe_adapter.budget_ledger import BudgetLedger
led = BudgetLedger(sys.argv[1], token_cap=500)
ok, info = led.reserve(150, 500, invocation='inv-rcpt-crash')
assert ok
led.mark_dispatched(info['leaseId'])
req = urllib.request.Request(sys.argv[2] + '/chat/completions', data=b'{}', method='POST',
                             headers={'Content-Type': 'application/json'})
with urllib.request.urlopen(req, timeout=10) as r:
    raw = r.read()
open(sys.argv[3], 'wb').write(raw)
os._exit(0)
""", str(self.root), provider.base_url, str(receipt_file)], check=True, env=env)
        led = BudgetLedger(self.root, token_cap=500)
        self.addCleanup(led.close)
        led.recover()
        snap_before = led.snapshot()
        self.assertEqual(snap_before["pendingCalls"], 1)
        self.assertEqual(snap_before["remainingTokens"], 350)
        raw = receipt_file.read_bytes()
        doc = json.loads(raw)
        res = led.settle(
            "inv-rcpt-crash", doc["usage"], True,
            receipt_id=doc["receipt_id"], cost=doc["cost_usd"],
            payload_hash=hashlib.sha256(raw).hexdigest(),
        )
        self.assertTrue(res["settled"])
        snap = led.snapshot()
        self.assertEqual(snap["remainingTokens"], 430)
        self.assertEqual(snap["verifiedTokens"], 70)
        self.assertEqual(snap["pendingCalls"], 0)
        self.assertEqual(provider.calls, 1)
        report_metrics("04_receipt_received_crash_before_settle", snap, provider.calls)

    def test_05_duplicate_submit_after_settle(self):
        provider = MockProvider("ok", tokens=90, receipt_id="rcpt-dup-1", cost_usd=0.04)
        self.addCleanup(provider.close)
        ctrl = _Control(self.root, 800)
        proxy = BudgetProxy(ctrl, provider.base_url, lambda: "k", prompt_estimator=lambda _: 40).start()
        self.addCleanup(proxy.stop)
        body = {"model": "m", "messages": [{"role": "user", "content": "once"}], "max_tokens": 80}
        s1, _ = post_proxy(proxy.base_url, body, {"X-Budget-Invocation": "inv-once"})
        s2, doc2 = post_proxy(proxy.base_url, body, {"X-Budget-Invocation": "inv-once"})
        self.assertEqual(s1, 200)
        self.assertEqual(s2, 403)
        self.assertEqual(doc2["error"]["message"], "duplicate_invocation")
        for _ in range(3):
            r = proxy.ledger.settle("inv-once", {"total_tokens": 90, "prompt_tokens": 45, "completion_tokens": 45},
                                    True, receipt_id="rcpt-dup-1", cost=0.04)
            self.assertEqual(r["reason"], "duplicate_receipt")
        snap = proxy.ledger.snapshot()
        self.assertEqual(provider.calls, 1)
        self.assertEqual(snap["verifiedTokens"], 90)
        self.assertEqual(snap["remainingTokens"], 710)
        self.assertEqual(snap["pendingCalls"], 0)
        report_metrics("05_duplicate_submit_after_settle", snap, provider.calls)

    def test_06_same_receipt_different_content(self):
        provider = MockProvider("ok", tokens=50, receipt_id="rcpt-shared-id")
        self.addCleanup(provider.close)
        ctrl = _Control(self.root, 500)
        proxy = BudgetProxy(ctrl, provider.base_url, lambda: "k", prompt_estimator=lambda _: 30).start()
        self.addCleanup(proxy.stop)
        s1, _ = post_proxy(proxy.base_url, {"model": "m", "messages": [{"role": "user", "content": "A"}], "max_tokens": 50},
                           {"X-Budget-Invocation": "inv-A"})
        provider.content = "DIFFERENT_CONTENT_B"
        s2, doc2 = post_proxy(proxy.base_url, {"model": "m", "messages": [{"role": "user", "content": "B"}], "max_tokens": 50},
                              {"X-Budget-Invocation": "inv-B"})
        self.assertEqual(s1, 200)
        self.assertEqual(s2, 502)
        self.assertEqual(doc2["error"]["message"], "receipt_conflict")
        c_res = proxy.ledger.settle("inv-A", {"total_tokens": 50, "prompt_tokens": 25, "completion_tokens": 25},
                                    True, receipt_id="rcpt-shared-id", payload_hash="different-payload-hash")
        self.assertEqual(c_res["reason"], "receipt_conflict")
        snap = proxy.ledger.snapshot()
        self.assertEqual(snap["verifiedTokens"], 50)
        self.assertEqual(snap["pendingCalls"], 1)
        self.assertEqual(snap["remainingTokens"], 370)
        self.assertEqual(provider.calls, 2)
        report_metrics("06_same_receipt_different_content", snap, provider.calls)

    def test_07_multi_member_contention(self):
        provider = MockProvider("ok", tokens=100, cost_usd=0.01)
        self.addCleanup(provider.close)
        budget = UnifiedBudget(self.root, max_total_tokens=700, max_steps=20, upstream=provider.base_url)
        self.addCleanup(budget.close)
        leases = [budget.acquire_member_lease(f"member-{i}", max_tokens=260, pool="execution") for i in range(4)]

        def worker(idx: int):
            lease, oks = leases[idx], 0
            for step in range(3):
                r = lease.chat("worker", "m", [{"role": "user", "content": f"w{idx}-{step}"}],
                               max_tokens=100, json_mode=False, invocation=f"m{idx}-s{step}")
                if r["ok"]:
                    oks += 1
            return oks

        with ThreadPoolExecutor(4) as ex:
            counts = list(ex.map(worker, range(4)))
        snap = budget.ledger()
        self.assertGreaterEqual(snap["remainingTokens"], 0)
        self.assertLessEqual(snap["spent"] + snap["activeReserved"], 700)
        for i in range(4):
            ml = snap["memberLeases"][f"member-{i}"]
            self.assertLessEqual(ml["spentTokens"] + ml["activeTokens"], 260)
        self.assertEqual(provider.calls, sum(counts))
        report_metrics("07_multi_member_contention", snap, provider.calls)

    def test_08_late_settlement(self):
        provider = MockProvider("drop_after_receive")
        self.addCleanup(provider.close)
        ctrl = _Control(self.root, 500)
        proxy = BudgetProxy(ctrl, provider.base_url, lambda: "k", prompt_estimator=lambda _: 40).start()
        self.addCleanup(proxy.stop)
        s, _ = post_proxy(proxy.base_url, {"model": "m", "messages": [{"role": "user", "content": "late"}], "max_tokens": 110},
                          {"X-Budget-Invocation": "inv-late-1"})
        self.assertEqual(s, 599)
        self.assertEqual(proxy.ledger.snapshot()["pendingCalls"], 1)
        self.assertEqual(proxy.ledger.snapshot()["remainingTokens"], 350)
        rec = proxy.ledger.reconcile(
            "inv-late-1",
            usage={"prompt_tokens": 20, "completion_tokens": 25, "total_tokens": 45},
            cost=0.015, receipt_id="rcpt-late-verified", resolved_by="late_webhook",
        )
        self.assertTrue(rec["reconciled"])
        snap = proxy.ledger.snapshot()
        self.assertEqual(snap["remainingTokens"], 455)
        self.assertEqual(snap["verifiedTokens"], 45)
        self.assertEqual(snap["pendingCalls"], 0)
        self.assertEqual(provider.calls, 1)
        report_metrics("08_late_settlement", snap, provider.calls)

    def test_09_cancel_vs_settle_race(self):
        provider = MockProvider("ok", tokens=60)
        self.addCleanup(provider.close)
        led = BudgetLedger(self.root, token_cap=500)
        self.addCleanup(led.close)
        ok, info = led.reserve(100, 500, invocation="inv-race")
        self.assertTrue(ok)
        lid = info["leaseId"]
        barrier = threading.Barrier(2)

        def do_cancel():
            barrier.wait()
            return led.cancel_unsent(lid)

        def do_settle():
            barrier.wait()
            return led.settle(lid, {"total_tokens": 60, "prompt_tokens": 30, "completion_tokens": 30},
                              True, receipt_id="rcpt-race")

        with ThreadPoolExecutor(2) as ex:
            fc, fs = ex.submit(do_cancel), ex.submit(do_settle)
            rc, rs = fc.result(), fs.result()
        self.assertNotEqual(bool(rc.get("cancelled")), bool(rs.get("settled")))
        ok2, info2 = led.reserve(50, 500, invocation="inv-sent")
        self.assertTrue(ok2)
        led.mark_dispatched(info2["leaseId"])
        c2 = led.cancel_unsent(info2["leaseId"])
        self.assertFalse(c2["cancelled"])
        self.assertEqual(c2["reason"], "already_dispatched_cannot_release")
        led.settle(info2["leaseId"], {"total_tokens": 40, "prompt_tokens": 20, "completion_tokens": 20},
                   True, receipt_id="rcpt-sent")
        snap = led.snapshot()
        expected_settled = 100 if rs.get("settled") else 40
        self.assertEqual(snap["verifiedTokens"], expected_settled)
        self.assertEqual(snap["remainingTokens"], 500 - expected_settled)
        self.assertEqual(snap["activeReserved"], 0)
        self.assertEqual(snap["pendingCalls"], 0)
        report_metrics("09_cancel_vs_settle_race", snap, provider.calls)

    def test_10_review_budget_protected_from_execution(self):
        provider = MockProvider("ok", tokens=100)
        self.addCleanup(provider.close)
        budget = UnifiedBudget(
            self.root, max_total_tokens=1000, max_steps=20, upstream=provider.base_url,
            pools={
                "execution": {"reserved_floor": 0, "max_tokens": 500, "protected": False},
                "review": {"reserved_floor": 300, "max_tokens": 300, "protected": True},
                "rework": {"reserved_floor": 200, "max_tokens": 200, "protected": True},
            },
        )
        self.addCleanup(budget.close)
        exec_ok, exec_blocked = 0, 0
        for i in range(6):
            r = budget.chat("worker", "m", [{"role": "user", "content": f"build-{i}"}],
                            max_tokens=100, json_mode=False, pool="execution", invocation=f"exec-{i}")
            if r["ok"]:
                exec_ok += 1
            else:
                exec_blocked += 1
        self.assertGreater(exec_blocked, 0)
        rev = budget.chat("reviewer", "m", [{"role": "user", "content": "audit"}],
                          max_tokens=100, json_mode=False, pool="review", invocation="rev-1")
        self.assertTrue(rev["ok"], rev)
        snap = budget.ledger()
        self.assertLessEqual(snap["pools"]["execution"]["spentTokens"], 500)
        self.assertEqual(snap["pools"]["review"]["spentTokens"], 100)
        self.assertEqual(provider.calls, exec_ok + 1)
        report_metrics("10_review_budget_protected_from_execution", snap, provider.calls)

    def test_11_unknown_price_never_zero(self):
        provider = MockProvider("no_price", tokens=75)
        self.addCleanup(provider.close)
        budget = UnifiedBudget(self.root / "open", max_total_tokens=500, max_steps=5, upstream=provider.base_url)
        self.addCleanup(budget.close)
        r = budget.chat("worker", "m", [{"role": "user", "content": "unpriced"}],
                        max_tokens=100, json_mode=False, invocation="inv-unpriced")
        self.assertTrue(r["ok"])
        snap = budget.ledger()
        self.assertIsNone(snap["knownCostUsd"])
        self.assertIsNone(budget.summary()["cost_usd"])
        self.assertEqual(snap["costUnknownCalls"], 1)
        capped = UnifiedBudget(self.root / "capped", max_total_tokens=500, max_steps=5,
                               upstream=provider.base_url, cost_cap_usd=1.0)
        self.addCleanup(capped.close)
        r_cap = capped.chat("worker", "m", [{"role": "user", "content": "no-bound"}],
                            max_tokens=100, json_mode=False, invocation="inv-cap-nobound")
        self.assertFalse(r_cap["ok"])
        self.assertEqual(provider.calls, 1)
        report_metrics("11_unknown_price_never_zero", snap, provider.calls)

    def test_12_legacy_ledger_recovery(self):
        provider = MockProvider("ok", tokens=40)
        self.addCleanup(provider.close)
        db_path = self.root / DB_NAME
        c = sqlite3.connect(db_path)
        c.execute("CREATE TABLE totals (id INTEGER PRIMARY KEY CHECK (id=1), spent INTEGER NOT NULL,"
                  " prompt INTEGER NOT NULL, completion INTEGER NOT NULL, unknown_usage INTEGER NOT NULL,"
                  " settled INTEGER NOT NULL, charged_leases INTEGER NOT NULL)")
        c.execute("CREATE TABLE leases (lease_id TEXT PRIMARY KEY, reserved INTEGER NOT NULL,"
                  " status TEXT NOT NULL, charged INTEGER, pid INTEGER, created REAL)")
        c.execute("INSERT INTO totals VALUES (1, 120, 60, 60, 0, 1, 0)")
        c.execute("INSERT INTO leases VALUES ('legacy-settled-1', 120, 'settled', 120, 111, 1700000000.0)")
        c.execute("INSERT INTO leases VALUES ('legacy-active-crash', 80, 'active', NULL, 222, 1700000001.0)")
        c.commit()
        c.close()
        led = BudgetLedger(self.root, token_cap=500)
        self.addCleanup(led.close)
        rec = led.recover()
        self.assertEqual(rec["chargedLeases"], 1)
        self.assertEqual(rec["chargedTokens"], 80)
        snap = led.snapshot()
        self.assertEqual(snap["spent"], 200)
        self.assertEqual(snap["remainingTokens"], 300)
        self.assertEqual(snap["pendingCalls"], 1)
        self.assertIsNone(snap["knownCostUsd"])
        report_metrics("12_legacy_ledger_recovery", snap, provider.calls)


if __name__ == "__main__":
    unittest.main()
