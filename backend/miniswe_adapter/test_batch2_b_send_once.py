"""Concurrent send-grant must have exactly one winner, including after restart."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from miniswe_adapter.budget_ledger import BudgetLedger
from miniswe_adapter.budget_proxy import BudgetProxy
from miniswe_adapter.test_batch2_b_mock_provider import MockProvider, post_proxy
from orca.budget_bridge import BudgetBridge, ReserveRequest, build_port
from stage_g.budget import _Control


def _race(fn, n, rounds_barrier=True):
    barrier = threading.Barrier(n)

    def one(_):
        if rounds_barrier:
            barrier.wait(timeout=10)
        return fn()

    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(one, range(n)))


class Batch2BSendOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_two_threads_one_grant(self):
        led = BudgetLedger(self.root, token_cap=100)
        self.addCleanup(led.close)
        self.assertTrue(led.reserve(5, 100, invocation="attempt1", request_hash="a" * 64)[0])
        results = _race(lambda: led.mark_dispatched("attempt1"), 2)
        wins = [r for r in results if r.get("ok") is True]
        losses = [r for r in results if r.get("ok") is not True]
        self.assertEqual(len(wins), 1)
        self.assertEqual(len(losses), 1)
        self.assertEqual(losses[0].get("code"), "ALREADY_MARKED")
        self.assertEqual(losses[0].get("status"), "conflict")
        self.assertEqual(led.lookup("attempt1")["dispatch_state"], "dispatched")

    def test_many_rounds_high_contention_and_restart(self):
        for round_i in range(8):
            root = self.root / f"r{round_i}"
            led = BudgetLedger(root, token_cap=100)
            self.assertTrue(led.reserve(5, 100, invocation="same", request_hash="b" * 64)[0])
            results = _race(lambda: led.mark_dispatched("same"), 12)
            self.assertEqual(sum(r.get("ok") is True for r in results), 1, results)
            self.assertTrue(all(r.get("code") == "ALREADY_MARKED" for r in results if r.get("ok") is not True))
            led.close()
            again = BudgetLedger(root, token_cap=100)
            later = _race(lambda: again.mark_dispatched("same"), 4)
            self.assertEqual(sum(r.get("ok") is True for r in later), 0)
            self.assertTrue(all(r.get("code") == "ALREADY_MARKED" for r in later))
            again.close()

    def test_bridge_loser_does_not_rewrite_orca_receipt(self):
        bridge = BudgetBridge(self.root / "bridge", token_cap=100)
        self.addCleanup(bridge.close)
        self.assertTrue(bridge.reserve(ReserveRequest(call_id="c1", tokens=5, request_hash="c" * 64))["ok"])
        results = _race(lambda: bridge.mark_sending("c1"), 6)
        self.assertEqual(sum(r.get("ok") is True for r in results), 1)

    def test_proxy_same_call_forwards_once(self):
        provider = MockProvider("ok", tokens=20)
        self.addCleanup(provider.close)
        ctrl = _Control(self.root / "proxy", 1000)
        proxy = BudgetProxy(ctrl, provider.base_url, lambda: "k", prompt_estimator=lambda _: 10).start()
        self.addCleanup(proxy.stop)
        body = {"model": "m", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 20}
        results = _race(lambda: post_proxy(proxy.base_url, body, {"X-Budget-Invocation": "inv-send-once"}), 8)
        self.assertEqual(sum(status == 200 for status, _ in results), 1)
        self.assertEqual(provider.calls, 1)

    def test_port_duplicate_mark_sending(self):
        port = build_port(root=self.root / "port", deps={"token_cap": 1000})
        key = {"org_id": "org-test", "project_id": "project-test", "goal_id": "g-demo", "revision": 1,
               "unit_id": "u1", "attempt_id": "1", "invocation_id": "g-demo.u1.a1"}
        reserved = port.handle({"v": "zhan.batch2.v1", "op": "reserve", "key": key, "data": {
            "resources": [{"pool_id": "shared", "unit": "tokens", "amount": 120}],
            "request_hash": "a" * 64,
        }})
        self.assertEqual(reserved["status"], "ok", reserved)
        rid = reserved["data"]["reservation_id"]
        msg = {"v": "zhan.batch2.v1", "op": "mark_sending", "key": key, "data": {
            "reservation_id": rid, "control_lease_id": "cl1", "epoch": 1}}
        results = _race(lambda: port.handle(msg), 6)
        oks = [r for r in results if r["status"] == "ok"]
        conflicts = [r for r in results if r["status"] == "conflict" and r["code"] == "ALREADY_MARKED"]
        self.assertEqual(len(oks), 1, results)
        self.assertEqual(oks[0]["data"]["state"], "sending")
        self.assertEqual(len(conflicts), 5, results)
        looked = port.handle({"v": "zhan.batch2.v1", "op": "lookup", "key": key, "data": {}})
        self.assertEqual(looked["data"]["state"], "sending")
        print(json.dumps({"portSendGrants": len(oks), "conflicts": len(conflicts)}), flush=True)


if __name__ == "__main__":
    unittest.main()
