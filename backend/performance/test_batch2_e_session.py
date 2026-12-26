"""Independent durable reference ledger, subprocess crashes and concurrent limits."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from miniswe_adapter.budget_ledger import BudgetLedger
from performance.session_ledger import SessionLedger, VersionLedger, SessionProxy
from stage_g.budget import _Control


class Session(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def ledger(self, cls=VersionLedger, **options):
        ledger = cls(self.path, **options)
        self.addCleanup(ledger.detach)
        return ledger

    def child(self, code):
        return subprocess.run([sys.executable, "-c", """
import sys, os, sqlite3
from performance.session_ledger import VersionLedger
from miniswe_adapter.budget_ledger import BudgetLedger
path = sys.argv[1]
""" + code, str(self.path)], capture_output=True, text=True, timeout=12,
                              env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])))

    def test_full_per_commit_and_rollback(self):
        for cls in (SessionLedger, VersionLedger):
            with self.subTest(cls=cls.__name__):
                a = self.ledger(cls, token_cap=10)
                self.assertEqual(a._db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(a._db.execute("PRAGMA synchronous").fetchone()[0], 2)
                old = a.snapshot()
                with self.assertRaisesRegex(ValueError, "simulated"):
                    with a._transaction() as db:
                        db.execute("UPDATE totals SET spent=8")
                        raise ValueError("simulated failure")
                self.assertFalse(a._db.in_transaction)
                self.assertEqual(a.snapshot(), old)
                self.assertEqual(BudgetLedger(self.path).snapshot(), old)
                a.detach()
                a.detach()
                self.assertIsNone(a._db)
                self.assertEqual(a.snapshot(), old)

    def test_cross_process_cost_conflict_and_limit_invalidation(self):
        a = self.ledger(token_cap=1200, step_cap=100)
        a.snapshot()["spent"] = 20000
        self.assertEqual(a.snapshot()["spent"], 0)
        self.assertEqual(a.hits, 1)
        result = self.child("""
l = BudgetLedger(path, token_cap=70, step_cap=2)
ok, hold = l.reserve(50, 70, invocation="a")
if not ok: raise ValueError(hold)
l.settle(hold["leaseId"], None, False)
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(a.snapshot()["maxSteps"], 2)
        self.assertEqual(a.snapshot()["pendingTokens"], 50)
        self.assertFalse(a.reserve(21, 1200)[0])
        external = BudgetLedger(self.path)
        lid = external.lookup("a")["lease_id"]
        for _ in range(2):
            external.settle(lid, {"total_tokens": 10}, True, receipt_id="r1", cost=.05)
            self.assertEqual(a.snapshot(), external.snapshot())
            self.assertEqual(a.snapshot()["knownCostUsd"], .05)
        self.assertTrue(a.reserve(60, 1200, invocation="b")[0])
        a.snapshot()
        external.settle(lid, {"total_tokens": 8}, True, receipt_id="r2")
        self.assertEqual(a.snapshot()["conflicts"], 1)
        self.assertFalse(a.reserve(1, 10000)[0])

    def test_race_during_miss_does_not_cache_previous_generation(self):
        a = self.ledger()
        external = BudgetLedger(self.path)
        original = BudgetLedger.snapshot

        def race(ledger):
            result = original(ledger)
            external.reserve(7, 100, invocation="parallel")
            return result

        with patch.object(BudgetLedger, "snapshot", race):
            self.assertEqual(a.snapshot()["activeReserved"], 0)
        self.assertEqual(a.snapshot()["activeReserved"], 7)

    def test_contention_one_cap_and_no_duplicates(self):
        left = self.ledger(token_cap=1000, step_cap=7)
        right = self.ledger(SessionLedger, token_cap=2000, step_cap=10)
        old = BudgetLedger(self.path)
        instances = [left, right, old]

        def reserve(i):
            l = instances[i % 3]
            l.snapshot()
            return l.reserve(150, 5000, invocation=str(i % 10))

        with ThreadPoolExecutor(8) as pool:
            successes = [r for ok, r in pool.map(reserve, range(60)) if ok]
        self.assertEqual(len(successes), 6)
        self.assertEqual(len({r["invocation"] for r in successes}), 6)
        self.assertEqual(left.snapshot()["activeReserved"], 900)
        self.assertEqual(left.snapshot(), old.snapshot())
        for info in successes:
            right.settle(info["leaseId"], {"total_tokens": 22}, True)
        self.assertEqual(left.snapshot()["spent"], 132)
        self.assertTrue(left.reserve(10, 5000, invocation="last")[0])
        self.assertFalse(right.reserve(10, 5000, invocation="extra")[0])
        self.assertEqual(left.snapshot(), old.snapshot())

    def test_abrupt_exit_before_and_after_commits(self):
        root = self.path
        for case in ("uncommitted", "reserved", "unknown", "settled"):
            with self.subTest(case=case):
                self.path = root / case
                code = """
l = VersionLedger(path, token_cap=100, step_cap=2)
if case == "uncommitted":
    with l._transaction() as db:
        db.execute("UPDATE totals SET spent=90")
        os._exit(17)
ok, hold = l.reserve(80, 100, invocation="crash")
if not ok: raise ValueError(hold)
if case == "reserved": os._exit(17)
if case == "unknown":
    l.settle(hold["leaseId"], None, False)
else:
    l.settle(hold["leaseId"], {"total_tokens": 12}, True, receipt_id="bill", cost=.02)
os._exit(17)
"""
                result = self.child(f"case={case!r}\n" + code)
                self.assertEqual(result.returncode, 17, result.stderr)
                old = BudgetLedger(self.path)
                self.assertEqual(old.recover()["chargedLeases"], int(case == "reserved"))
                self.assertEqual(old.recover()["chargedLeases"], 0)
                snap = old.snapshot()
                self.assertEqual(snap["spent"], {"reserved": 80, "unknown": 80,
                                                  "uncommitted": 0, "settled": 12}[case])
                if case != "uncommitted":
                    self.assertFalse(old.reserve(80, 100, invocation="crash")[0])
                    lid = old.lookup("crash")["lease_id"]
                    for _ in range(2):
                        old.settle(lid, {"total_tokens": 12}, True, receipt_id="bill", cost=.02)
                    self.assertEqual(old.snapshot()["spent"], 12)
                    self.assertEqual(old.snapshot()["pendingTokens"], 0)
                with closing(sqlite3.connect(old.path)) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_wrong_process_or_replaced_file_is_never_cached(self):
        a = self.ledger()
        a.snapshot()
        with patch("os.getpid", return_value=a._pid+1):
            with self.assertRaises(RuntimeError):
                a.snapshot()
        a.path.rename(self.path / "previous")
        try:
            a.path.touch()
            with self.assertRaisesRegex(RuntimeError, "replaced"):
                a.snapshot()
            with self.assertRaisesRegex(RuntimeError, "replaced"):
                a.reserve(1, 100)
        finally:
            (self.path / "previous").replace(a.path)

    def test_constructor_start_errors_and_stop_do_not_leak(self):
        before = len(os.listdir("/proc/self/fd"))
        with patch("miniswe_adapter.budget_proxy.BudgetLedger", VersionLedger):
            ctl = _Control(self.path, 500)
            with patch("miniswe_adapter.budget_proxy.ThreadingHTTPServer", side_effect=OSError):
                with self.assertRaises(OSError):
                    SessionProxy(ctl, "http://127.0.0.1", lambda: "")
            p = SessionProxy(ctl, "http://127.0.0.1", lambda: "")
            with patch.object(p.thread, "start", side_effect=RuntimeError):
                with self.assertRaises(RuntimeError):
                    p.start()
            self.assertIsNone(p.ledger._db)
            for _ in range(20):
                p = SessionProxy(ctl, "http://127.0.0.1", lambda: "").start()
                p.stop()
                p.stop()
                self.assertIsNone(p.ledger._db)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)
