"""Loopback only. All assertions use fresh ledger reads and independent receipts."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from miniswe_adapter.budget_ledger import BudgetLedger
from performance.wakeup_proxy import DrainError, WakeBudgetProxy
from stage_g.budget import _Control, UnifiedBudget
from stage_g.tests.mock_upstream import MockUpstream, chat_reply


def send(proxy, invocation):
    req = urllib.request.Request(proxy.base_url + "/chat/completions",
                                 json.dumps({"messages": [], "max_tokens": 50}).encode(),
                                 {"X-Budget-Invocation": invocation})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            response.read()
            return response.status
    except urllib.error.HTTPError as exc:
        with exc:
            exc.read()
            return exc.code


def reply(rid, amount=11):
    status, body = chat_reply("ok", amount, 2)
    return status, dict(body, receipt_id=rid, cost_usd=.01)


class Close(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def server(self, responder):
        upstream = MockUpstream(responder)
        self.addCleanup(upstream.close)
        return upstream

    def start(self, upstream="http://127.0.0.1", **kwargs):
        p = WakeBudgetProxy(_Control(self.root, 10000), upstream, lambda: "", **kwargs).start()
        self.addCleanup(p.stop)
        return p

    def closed(self, proxy):
        self.assertFalse(proxy.thread.is_alive())
        self.assertEqual(proxy.server.fileno(), -1)
        self.assertEqual(proxy._wake.fileno(), -1)
        self.assertEqual(proxy._clients, {})
        with self.assertRaises(OSError):
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=1):
                pass

    def test_close_during_forward_does_not_cut_off_usage(self):
        entered, resume = threading.Event(), threading.Event()

        def hold(body, n):
            entered.set()
            resume.wait(6)
            return reply("first")

        up = self.server(hold)
        p = self.start(up.base)
        with ThreadPoolExecutor(4) as pool:
            pending = pool.submit(send, p, "one")
            try:
                self.assertTrue(entered.wait(3))
                first = pool.submit(p.stop)
                self.assertTrue(p._stopping.wait(2))
                second = pool.submit(p.stop)
                self.assertFalse(p.reserve({"max_tokens": 1})[0])
                self.assertEqual(BudgetLedger(self.root).snapshot()["activeLeases"], 1)
                self.assertFalse(first.done())
                self.assertFalse(second.done())
            finally:
                resume.set()
            self.assertEqual(pending.result(3), 200)
            first.result(3)
            second.result(3)
        self.closed(p)
        self.assertEqual(len(up.requests), 1)
        snap = BudgetLedger(self.root).snapshot()
        self.assertEqual(snap, p.final_snapshot)
        self.assertEqual((snap["spent"], snap["activeReserved"], snap["knownCostUsd"]), (13, 0, .01))
        self.assertEqual(p.ledger.lookup("one")["receipt"], "first")

    def test_timeout_preserves_hold_and_late_receipt(self):
        release = threading.Event()

        def delay(body, n):
            release.wait(3)
            return reply("delayed")

        up = self.server(delay)
        p = self.start(up.base)
        p.upstream_timeout = .15
        try:
            self.assertEqual(send(p, "later"), 599)
            p.stop()
        finally:
            release.set()
        self.closed(p)
        ledger = BudgetLedger(self.root)
        row = ledger.lookup("later")
        old = ledger.snapshot()
        self.assertEqual((old["spent"], old["pendingTokens"]), (row["reserved"],)*2)
        self.assertEqual(old["pendingCalls"], 1)
        self.assertIsNone(old["knownCostUsd"])
        self.assertEqual(ledger.recover()["chargedTokens"], 0)
        self.assertFalse(ledger.reserve(10, 10000, invocation="later")[0])
        for _ in range(2):
            ledger.settle(row["lease_id"], {"total_tokens": 13}, True, receipt_id="delayed", cost=.01)
        snap = ledger.snapshot()
        self.assertEqual((snap["spent"], snap["pendingTokens"], snap["calls"]), (13, 0, 1))
        self.assertEqual(len(up.requests), 1)

    def test_unknown_and_reconciliation_after_restart(self):
        up = self.server(lambda body, n: (500, {}))
        with patch("stage_g.budget.BudgetProxy", WakeBudgetProxy), patch.dict(os.environ, {"STAGE_E_TEST_API_KEY": ""}):
            def budget():
                return UnifiedBudget(self.root, max_total_tokens=10000, max_steps=2, upstream=up.base)
            old = budget()
            try:
                result = old.chat("planner", "mock", [], max_tokens=20, invocation="u")
            finally:
                old.close()
            p = budget()
            try:
                self.assertFalse(p.chat("planner", "mock", [], max_tokens=20, invocation="u")["ok"])
                self.assertGreater(p.summary()["pendingTokens"], 0)
                p.proxy.ledger.settle(result["receipt"]["leaseId"], {"total_tokens": 12}, True,
                                      receipt_id="late")
                self.assertEqual(p.summary()["verifiedTokens"], 12)
                self.assertEqual(p.summary()["pendingTokens"], 0)
                self.assertEqual(len(up.requests), 1)
            finally:
                p.close()

    def test_conflict_blocks_after_restart(self):
        up = self.server(lambda body, n: reply("shared"))
        p = self.start(up.base)
        self.assertEqual(send(p, "a"), 200)
        self.assertEqual(send(p, "b"), 502)
        p.stop()
        new = self.start(up.base)
        self.assertEqual(send(new, "c"), 403)
        new.stop()
        self.assertEqual(len(up.requests), 2)
        self.assertEqual(new.final_snapshot["conflicts"], 1)
        self.assertEqual(new.final_snapshot["pendingTokens"], new.ledger.lookup("b")["reserved"])

    def test_idle_partial_body_cannot_authorize_after_stop(self):
        p = self.start()
        with socket.create_connection(("127.0.0.1", p.port), timeout=2) as conn:
            conn.sendall(b"POST /v1/chat/completions HTTP/1.0\r\nContent-Length: 99\r\n\r\n"
                         b'{"max_tokens": 5}')
            for _ in range(100):
                if p._clients:
                    break
                time.sleep(.01)
            self.assertTrue(p._clients)
            p.stop()
        self.closed(p)
        self.assertEqual(p.final_snapshot["calls"], 0)

    def test_unpaired_direct_call_remains_pending_until_receipt(self):
        p = self.start()
        ok, info = p.reserve({"max_tokens": 50}, invocation="unclear")
        self.assertTrue(ok)
        p.stop()
        p.stop()
        self.closed(p)
        snap = p.final_snapshot
        self.assertEqual((snap["activeLeases"], snap["pendingCalls"], snap["spent"]),
                         (0, 1, info["reservedTokens"]))
        self.assertIsNone(p.ledger.lookup("unclear")["receipt"])
        new = self.start()
        self.assertEqual(new.recovered["chargedTokens"], 0)
        self.assertEqual(new.ledger.snapshot()["pendingTokens"], info["reservedTokens"])
        self.assertFalse(new.reserve({"max_tokens": 50}, invocation="unclear")[0])
        for _ in range(2):
            new.release(info["reservedTokens"], {"total_tokens": 9}, .01, info["leaseId"])
        new.stop()
        self.assertEqual(new.final_snapshot["pendingTokens"], 0)
        self.assertEqual(new.final_snapshot["spent"], 9)

    def test_never_sweep_untracked_reservation(self):
        p = WakeBudgetProxy(_Control(self.root, 1000), "http://127.0.0.1", lambda: "").start()
        ok, info = p.ledger.reserve(80, 1000, invocation="external")
        self.assertTrue(ok)
        for _ in range(2):
            with self.assertRaises(DrainError):
                p.stop()
        self.closed(p)
        self.assertEqual(p.final_snapshot["activeLeases"], 1)
        self.assertEqual(p.ledger.lookup("external")["status"], "active")

    def test_concurrent_admitted_handlers_and_disconnected_client(self):
        barrier = threading.Barrier(5)
        resume = threading.Event()

        def respond(body, n):
            barrier.wait(timeout=4)
            resume.wait(timeout=5)
            return reply(str(n))

        up = self.server(respond)
        p = self.start(up.base)
        with ThreadPoolExecutor(5) as pool:
            futures = [pool.submit(send, p, f"w{i}") for i in range(3)]
            with socket.create_connection(("127.0.0.1", p.port), timeout=2) as client:
                data = b'{"max_tokens": 20}'
                client.sendall(b"POST /v1/chat/completions HTTP/1.0\r\nX-Budget-Invocation: gone\r\n"
                               b"Content-Length: %d\r\n\r\n" % len(data) + data)
            try:
                barrier.wait(timeout=4)
                stopping = pool.submit(p.stop)
                self.assertTrue(p._stopping.wait(timeout=2))
                self.assertEqual(p.ledger.snapshot()["activeLeases"], 4)
            finally:
                resume.set()
            self.assertEqual([f.result(4) for f in futures], [200]*3)
            stopping.result(4)
        self.closed(p)
        self.assertEqual(len(up.requests), 4)
        self.assertEqual(p.final_snapshot["settled"], 4)
        self.assertEqual(p.final_snapshot["spent"], 52)

    def test_crash_after_forward_then_one_recovery(self):
        hit, resume = threading.Event(), threading.Event()

        def respond(body, n):
            hit.set()
            resume.wait(6)
            return reply("after-crash")

        up = self.server(respond)
        child = """
import sys
from pathlib import Path
from stage_g.budget import _Control
from performance.wakeup_proxy import WakeBudgetProxy
from performance.test_batch2_e_close import send
p = WakeBudgetProxy(_Control(Path(sys.argv[1]), 10000), sys.argv[2], lambda: '').start()
send(p, 'interrupted')
"""
        with subprocess.Popen([sys.executable, "-c", child, str(self.root), up.base],
                              env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))) as proc:
            try:
                self.assertTrue(hit.wait(4))
                row = BudgetLedger(self.root).lookup("interrupted")
                self.assertEqual(row["status"], "active")
            finally:
                proc.kill()
                proc.wait(timeout=5)
                resume.set()
        for i in range(2):
            new = self.start(up.base)
            self.assertEqual(new.recovered["chargedLeases"], int(i == 0))
            self.assertEqual(new.ledger.snapshot()["pendingTokens"], row["reserved"])
            self.assertEqual(send(new, "interrupted"), 403)
            new.stop()
        self.assertEqual(len(up.requests), 1)
        ledger = BudgetLedger(self.root)
        ledger.settle(row["lease_id"], {"total_tokens": 13}, True, receipt_id="after-crash")
        self.assertEqual(ledger.snapshot()["spent"], 13)

    def test_immediate_and_repeated_stop_no_leak(self):
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(40):
            p = WakeBudgetProxy(_Control(self.root, 1000), "http://127.0.0.1", lambda: "")
            p.start()
            p.stop()
            p.stop()
            self.assertFalse(p.thread.is_alive())
            with self.assertRaises(RuntimeError):
                p.start()
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    def test_start_failure_closes_descriptors(self):
        p = WakeBudgetProxy(_Control(self.root, 1000), "http://127.0.0.1", lambda: "")
        with patch.object(p.thread, "start", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                p.start()
        self.closed(p)

    def test_storage_error_on_actual_delivery_fails_closed(self):
        from http.client import RemoteDisconnected
        up = self.server(lambda body, n: reply("real-receipt"))
        p = WakeBudgetProxy(_Control(self.root, 10000), up.base, lambda: "").start()
        try:
            with patch.object(p.ledger, "settle", side_effect=OSError("simulated ledger failure")), \
                    patch.object(p.server, "handle_error") as handler_error:
                with self.assertRaises(RemoteDisconnected):
                    send(p, "failed-write")
                self.assertTrue(handler_error.called)
        finally:
            with self.assertRaises(DrainError):
                p.stop()
        self.closed(p)
        row = p.ledger.lookup("failed-write")
        self.assertEqual(row["status"], "active")
        new = self.start(up.base)
        self.assertEqual(new.recovered["chargedTokens"], row["reserved"])
        self.assertEqual(send(new, "failed-write"), 403)
        new.stop()
        self.assertEqual(new.final_snapshot["pendingTokens"], row["reserved"])
        self.assertEqual(len(up.requests), 1)

    def test_close_before_start_and_fail_closed_cost_cap(self):
        up = self.server(lambda body, n: reply("unexpected"))
        p = WakeBudgetProxy(_Control(self.root, 1000), up.base, lambda: "", cost_cap_usd=1)
        p.stop()
        self.closed(p)
        with self.assertRaises(RuntimeError):
            p.start()
        new = self.start(up.base)
        self.assertEqual(send(new, "blocked"), 403)
        new.stop()
        self.assertEqual(new.final_snapshot["calls"], 0)
        self.assertTrue(new.final_snapshot["costCapped"])
        self.assertEqual(up.requests, [])
