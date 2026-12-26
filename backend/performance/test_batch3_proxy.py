"""Loopback tests for the integrated account implementation and optional pool."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from performance.lifecycle import BoundedProxy, DrainError, LifecycleProxy, require_clear
from performance.test_batch2_e_close import send, reply
from stage_g.budget import _Control, UnifiedBudget
from stage_g.tests.mock_upstream import MockUpstream, chat_reply


class Proxy(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))

    def upstream(self, fn):
        up = MockUpstream(fn)
        self.stack.callback(up.close)
        return up

    def proxy(self, url, **kw):
        p = BoundedProxy(_Control(self.root,100000),url,lambda:"",**kw).start()
        self.stack.callback(p.stop)
        return p

    def test_pool_bounds_and_fresh_database(self):
        up = self.upstream(lambda _, n: reply(str(n)))
        proxy = self.proxy(up.base,slots=2)
        for i in range(32):
            self.assertEqual(send(proxy,f"job{i}"),200)
        self.assertLessEqual(len(proxy.ledger._conns),3)
        self.assertEqual(len(up.requests),32)
        require_clear(proxy)
        self.assertFalse(proxy.ledger._conns)
        self.assertTrue(all(not t.is_alive() for t in proxy._pool._threads))
        self.assertEqual(proxy.final_snapshot["calls"],32)
        self.assertEqual(len(proxy.ledger.entries()),32)
        self.assertFalse(proxy.ledger._conns)
        again = self.proxy(up.base)
        self.assertEqual(send(again,"job1"),403)
        self.assertEqual(len(up.requests),32)

    def test_fence_and_payload_not_lost(self):
        up = self.upstream(lambda _, n: reply("exact"))
        p = self.proxy(up.base)
        with ThreadPoolExecutor(4) as ex:
            statuses = list(ex.map(lambda _:send(p,"once"),range(4)))
        self.assertEqual(statuses.count(200),1)
        self.assertEqual(len(up.requests),1)
        p.stop()
        row = p.ledger.lookup("once")
        self.assertEqual(row["dispatch_state"],"settled")
        self.assertEqual(len(row["payload_hash"]),64)
        self.assertFalse(p.ledger.mark_dispatched("once")["ok"])
        result = p.ledger.settle(row["lease_id"],{"total_tokens":13,"prompt_tokens":11,
                                "completion_tokens":2},True,receipt_id="exact",payload_hash="x"*64)
        self.assertEqual(result["reason"],"receipt_conflict")
        with self.assertRaises(DrainError):
            require_clear(p)

    def test_pending_is_not_clear_and_late_receipt(self):
        up = self.upstream(lambda *_:(500,{}))
        p = self.proxy(up.base)
        self.assertEqual(send(p,"missing"),500)
        with self.assertRaises(DrainError):
            require_clear(p)
        self.assertGreater(p.final_snapshot["pendingTokens"],0)
        q = self.proxy(up.base)
        self.assertEqual(send(q,"missing"),403)
        self.assertEqual(len(up.requests),1)
        for _ in range(2):
            q.ledger.settle("missing",{"total_tokens":9},True,receipt_id="late",cost=.01)
        require_clear(q)
        self.assertEqual(q.final_snapshot["spent"],9)

    def test_price_required(self):
        up = self.upstream(lambda *_:chat_reply("ok"))
        p = self.proxy(up.base,require_known_cost=True)
        self.assertEqual(send(p,"unpriced"),200)
        self.assertEqual(send(p,"blocked"),403)
        with self.assertRaises(DrainError):
            require_clear(p)
        self.assertIsNone(p.final_snapshot["knownCostUsd"])

    def test_idle_saturation_and_stop(self):
        up = self.upstream(lambda *_:reply("unused"))
        p = self.proxy(up.base,slots=1)
        with socket.create_connection(("127.0.0.1",p.port),timeout=3) as slow:
            slow.sendall(b"POST /v1/a HTTP/1.0\r\nContent-Length: 99\r\n\r\n{")
            until = time.monotonic()+3
            while not p._clients and time.monotonic()<until:
                time.sleep(.001)
            self.assertTrue(p._clients)
            with socket.create_connection(("127.0.0.1",p.port),timeout=3) as excess:
                self.assertEqual(excess.recv(1),b"")
            self.assertEqual(p.rejected,1)
            with ThreadPoolExecutor(4) as ex:
                list(ex.map(lambda _:p.stop(),range(4)))
        self.assertFalse(up.requests)
        self.assertFalse(p.ledger._conns)
        self.assertFalse(p._clients)

    def test_nested_drains_after_delivery(self):
        entered,release = threading.Event(),threading.Event()
        def hold(*args):
            entered.set()
            release.wait(5)
            return reply("verified")
        up = self.upstream(hold)
        shared = self.proxy(up.base)
        local = LifecycleProxy(_Control(self.root/"local",10000),shared.base_url,lambda:"").start()
        self.stack.callback(local.stop)
        with ThreadPoolExecutor(3) as ex:
            future = ex.submit(send,local,"nested")
            try:
                self.assertTrue(entered.wait(3))
                stops = [ex.submit(p.stop) for p in (local,shared)]
                self.assertTrue(all(p._stopping.wait(2) for p in (local,shared)))
                self.assertFalse(any(s.done() for s in stops))
            finally:
                release.set()
            self.assertEqual(future.result(5),200)
            for s in stops:
                s.result(5)
        for p in (local,shared):
            require_clear(p)
            self.assertEqual(p.ledger.lookup("nested")["receipt"],"verified")
        self.assertEqual(local.ledger.lookup("nested")["payload_hash"],shared.ledger.lookup("nested")["payload_hash"])

    def test_bind_failure(self):
        before = len(os.listdir("/proc/self/fd"))
        with patch("miniswe_adapter.budget_proxy.ThreadingHTTPServer",side_effect=OSError):
            with self.assertRaises(OSError):
                LifecycleProxy(_Control(self.root,10000),"http://127.0.0.1",lambda:"")
        self.assertEqual(len(os.listdir("/proc/self/fd")),before)

    def test_summary_tampering(self):
        up = self.upstream(lambda *_:reply("record"))
        with patch("stage_g.budget.BudgetProxy",LifecycleProxy), patch.dict(os.environ,{"STAGE_E_TEST_API_KEY":""}):
            b = UnifiedBudget(self.root,max_total_tokens=5000,max_steps=2,upstream=up.base)
            try:
                self.assertTrue(b.chat("planner","mock",[],max_tokens=100)["ok"])
            finally:
                b.close()
            summary = b.summary()
            require_clear(b.proxy,summary)
            summary["calls"][0]["receiptId"] = "different"
            with self.assertRaises(DrainError):
                require_clear(b.proxy,summary)
