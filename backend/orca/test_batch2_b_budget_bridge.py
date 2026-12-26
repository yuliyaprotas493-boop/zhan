"""Batch 2-B unified BudgetBridge tests: Orca money + Token ledger + Slots + Lifecycle + Perf."""
from __future__ import annotations

import hashlib
import sys
import tempfile
import time
import unittest
from pathlib import Path

ORCA_DIR = Path(__file__).resolve().parent
BACKEND = ORCA_DIR.parent
for p in (str(BACKEND), str(ORCA_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from miniswe_adapter.budget_ledger_ops import rust_spend_verify  # noqa: E402
from orca.budget_bridge import BudgetBridge, ReserveRequest  # noqa: E402
import spend_account  # noqa: E402


class Batch2BBudgetBridgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _setup_orca_account(self) -> tuple[Path, dict, dict]:
        orca_root = self.root / "orca"
        policy = {
            "unit": "USD",
            "capMicros": 1_000_000,  # $1.00
            "routes": [
                {"sourceId": "src1", "model": "m-fast", "funding": "free", "reserveMicros": 200_000},
            ],
        }
        spend_account.configure(orca_root, policy, expected_revision=0)
        binding = {"sourceId": "src1", "model": "m-fast"}
        source = {"funding": "free"}
        return orca_root, binding, source

    def test_single_authority_no_double_deduction_and_unsent_cancel(self):
        orca_root, binding, source = self._setup_orca_account()
        bridge = BudgetBridge(
            self.root / "ledger", token_cap=1000, orca_root=orca_root, max_concurrency=2,
            pools={
                "execution": {"reserved_floor": 0, "max_tokens": 600, "protected": False},
                "review": {"reserved_floor": 250, "max_tokens": 250, "protected": True},
                "rework": {"reserved_floor": 150, "max_tokens": 150, "protected": True},
            },
        )
        self.addCleanup(bridge.close)

        # 1. Unpriced route must be rejected without leaking token reservation.
        unpriced = bridge.reserve(ReserveRequest(
            call_id="c-unpriced", tokens=100, binding={"sourceId": "src1", "model": "m-unknown"}, source=source,
        ))
        self.assertFalse(unpriced["ok"])
        self.assertEqual(unpriced["reason"], "cost_upper_bound_unavailable")
        self.assertEqual(bridge.query()["balance"], 1000)

        # 2. Priced route reserves tokens in BudgetLedger AND money in Orca (each deducted once!).
        r1 = bridge.reserve(ReserveRequest(
            call_id="c-1", tokens=150, goal_id="g-1", phase="attempt", binding=binding, source=source,
        ))
        self.assertTrue(r1["ok"])
        q1 = bridge.query(goal_id="g-1")
        self.assertEqual(q1["reserved"], 150)
        self.assertEqual(q1["money"]["heldMicros"], 200_000)
        self.assertEqual(q1["concurrency"]["active"], 1)

        # 3. Cancel unsent releases BOTH token hold and Orca money hold + concurrency slot.
        c_res = bridge.cancel("c-1", reason="aborted_before_send")
        self.assertTrue(c_res["cancelled"])
        self.assertTrue(c_res.get("moneyReleased"))
        q2 = bridge.query(goal_id="g-1")
        self.assertEqual(q2["balance"], 1000)
        self.assertEqual(q2["money"]["heldMicros"], 0)
        self.assertEqual(q2["concurrency"]["active"], 0)

        # 4. Reserve -> mark_dispatched -> settle settles tokens once and Orca money once.
        r2 = bridge.reserve(ReserveRequest(
            call_id="c-2", tokens=120, goal_id="g-1", phase="attempt", binding=binding, source=source,
        ))
        self.assertTrue(r2["ok"])
        bridge.mark_dispatched("c-2")
        self.assertFalse(bridge.cancel("c-2")["cancelled"])
        ev_hash = hashlib.sha256(b"invoice-line-c-2").hexdigest()
        s2 = bridge.settle(
            "c-2", usage={"prompt_tokens": 30, "completion_tokens": 40, "total_tokens": 70},
            receipt_id="rcpt-c2", cost_usd=0.18, actual_micros=180_000, evidence_sha256=ev_hash, wait_ms=120,
        )
        self.assertTrue(s2["settled"])
        q3 = bridge.query(goal_id="g-1")
        self.assertEqual(q3["balance"], 930)
        self.assertEqual(q3["settled"], 70)
        self.assertEqual(q3["money"]["spentMicros"], 180_000)
        self.assertEqual(q3["money"]["heldMicros"], 0)

    def test_degrade_pause_reject_and_concurrency_slots(self):
        bridge = BudgetBridge(self.root / "ledger2", token_cap=200, max_concurrency=1)
        self.addCleanup(bridge.close)
        r1 = bridge.reserve(ReserveRequest(call_id="s-1", tokens=120))
        self.assertTrue(r1["ok"])
        # Concurrency slot full -> pause when allow_pause=True.
        r_slot = bridge.reserve(ReserveRequest(call_id="s-2", tokens=50, allow_pause=True))
        self.assertEqual(r_slot["action"], "pause")
        self.assertEqual(r_slot["reason"], "concurrency_slots_full")
        bridge.settle("s-1", usage={"total_tokens": 120, "prompt_tokens": 60, "completion_tokens": 60}, receipt_id="r-s1")
        # 80 tokens left: requesting 150 with allow_degrade & min_tokens=50 -> degrade to 80!
        r_deg = bridge.reserve(ReserveRequest(call_id="s-3", tokens=150, allow_degrade=True, min_tokens=50))
        self.assertEqual(r_deg["action"], "degrade")
        self.assertEqual(r_deg["suggestedTokens"], 80)
        # Without degrade -> reject (no overdraft).
        r_rej = bridge.reserve(ReserveRequest(call_id="s-4", tokens=150))
        self.assertEqual(r_rej["action"], "reject")
        self.assertEqual(bridge.query()["balance"], 80)

    def test_full_7_phase_lifecycle_accounting(self):
        bridge = BudgetBridge(self.root / "ledger3", token_cap=2000)
        self.addCleanup(bridge.close)
        gid = "goal-lifecycle-1"
        for i, (ph, tok, cost, wms) in enumerate([
            ("plan", 100, 0.01, 50),
            ("attempt", 200, 0.02, 100),
            ("failure", 80, None, 200),
            ("retry", 150, 0.015, 80),
            ("review", 90, 0.009, 40),
            ("rework", 110, 0.011, 60),
        ]):
            cid = f"lc-{i}-{ph}"
            self.assertTrue(bridge.reserve(ReserveRequest(call_id=cid, tokens=tok, goal_id=gid, phase=ph))["ok"])
            bridge.mark_dispatched(cid)
            bridge.settle(cid, usage={"total_tokens": tok, "prompt_tokens": tok // 2, "completion_tokens": tok - tok // 2},
                          receipt_id=f"rcpt-{cid}", cost_usd=cost, wait_ms=wms)
        bridge.record_lifecycle(gid, "wait", tokens=0, wait_ms=500, note="human_approval_wait")
        lc = bridge.query(goal_id=gid)["lifecycle"]
        self.assertEqual(lc["totalTokens"], 730)
        self.assertEqual(lc["totalWaitMs"], 1030)
        self.assertEqual(lc["unknownCostCalls"], 1)  # failure phase had unknown cost
        self.assertFalse(lc["costKnown"])
        self.assertAlmostEqual(lc["knownCostUsd"], 0.065, places=6)
        for ph in ("plan", "attempt", "failure", "retry", "review", "rework", "wait"):
            self.assertIn(ph, lc["phases"])

    def test_perf_benchmark_and_rust_kernel_evaluation(self):
        bridge = BudgetBridge(self.root / "perf", token_cap=10_000_000)
        self.addCleanup(bridge.close)
        n = 100
        t0 = time.perf_counter()
        for i in range(n):
            cid = f"perf-{i}"
            ok = bridge.reserve(ReserveRequest(call_id=cid, tokens=100))["ok"]
            self.assertTrue(ok)
            bridge.settle(cid, usage={"total_tokens": 50, "prompt_tokens": 25, "completion_tokens": 25},
                          receipt_id=f"pr-{i}")
        dt_sqlite = time.perf_counter() - t0
        db_ops = bridge.query()["dbOps"]

        # Measure Rust console-core 'spend' kernel directly (10 calls) for real comparison.
        t1 = time.perf_counter()
        rust_hits = 0
        for i in range(10):
            v = rust_spend_verify(10_000_000, 0, i * 50, 100)
            if v and v.get("accepted"):
                rust_hits += 1
        dt_rust = time.perf_counter() - t1
        print(
            f"[BATCH2_B_PERF] sqlite_wal_pairs={n} elapsed_ms={dt_sqlite * 1000:.2f} "
            f"avg_pair_ms={(dt_sqlite / n) * 1000:.3f} throughput_pairs_per_sec={n / dt_sqlite:.1f} "
            f"db_ops={db_ops} | rust_spend_calls={rust_hits}/10 rust_avg_ms={(dt_rust / 10) * 1000:.3f}",
            flush=True,
        )
        self.assertEqual(rust_hits, 10)


if __name__ == "__main__":
    unittest.main()
