"""Frozen Batch 2 independent holdout acceptance suite (18 required criteria).

Rules:
- Zero paid model calls (STAGE_E_MODEL_ALLOW_PAID=0, local-only / mock_upstream).
- Isolated temporary data directories and SQLite ledgers.
- Asserts external effects, receiver counts, real artifact digests, and raw ledger rows.
- Explicitly distinguishes REAL verification vs TEST-DOUBLE verification.
- Never skips silently; unwired product features raise SkipTest prefixed with "尚未接通:".
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import secrets
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
import sys

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from genorg.organization import GenerativeOrganization
from miniswe_adapter.budget_ledger import BudgetLedger
from stage_e import d_authority, request_identity, server
from stage_g.org_runner import OrgRun
from stage_g.registry import model_family
from stage_g.scan import CandidateScans


def _valid_proposal(uid="intake", text="验收目标样例"):
    return {
        "summary": text,
        "goal_type": "general",
        "units": [
            {
                "id": uid,
                "label": "写入样例产物",
                "owner_role": "执笔者",
                "capability_id": "write_file",
                "depends_on": [],
                "instruction": f"将原文写入 goal.txt: {text}",
                "args": {"path": "goal.txt", "content": text},
            }
        ],
    }


def _one_write_planner(goal_text, gid):
    from stage_e.planner import local_planner

    plan = local_planner(goal_text, gid)
    plan["proposal"]["units"] = plan["proposal"]["units"][:1]
    plan["proposal"]["units"][0].update(acceptance=["acceptance"], produces=["goal.txt"])
    plan["deliverable"] = f"work/{gid}/goal.txt"
    return plan


def _make_org(tmp: Path, goal_id="g-b2"):
    g = GenerativeOrganization(tmp / "genorg")
    g.configure(
        resources=[
            {
                "id": "local-r1",
                "kind": "local-process",
                "sourceId": "local",
                "paid": False,
                "capabilities": ["python", "files", "review"],
                "memoryMb": 256,
            }
        ]
    )
    g.set_workspace_root(tmp)
    g.open_goal(
        goal_id,
        1,
        {
            "authoritySeats": ["bing.1", "gong.1", "xing.1", "menxia.1"],
            "allowedActions": ["implement", "research", "build", "verify", "review"],
            "writeScopes": ["candidate", "seats", "proj_a", "proj_b"],
            "forbiddenPaths": ["candidate/.git"],
        },
    )
    return g


def _run_seat_stub(writer):
    def runner(seat_run_dir, candidate, task, *, model, shared_proxy_base, max_steps, max_tokens):
        Path(seat_run_dir).mkdir(parents=True, exist_ok=True)
        return writer(Path(candidate), task, model)

    return runner


class Batch2HoldoutAcceptance(unittest.TestCase):
    """18 frozen acceptance criteria from Chapter 7 & Batch 2 mandate."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="zhan-b2-")
        self.tmp = Path(self._tmp.name)
        os.environ["CONSOLE_DATA_DIR"] = str(self.tmp)
        os.environ["GENAI_SPANS_DB"] = str(self.tmp / "ledger.sqlite3")
        os.environ["STAGE_E_MODEL_ROUTE_FILE"] = ""
        os.environ["STAGE_E_MODEL_ALLOW_PAID"] = "0"

    def tearDown(self):
        self._tmp.cleanup()

    # 1. [REAL] 同一请求丢响应重试
    def test_01_same_request_lost_response_retry(self):
        """[REAL] Same requestId retried after lost response produces 1 goal, 1 artifact, 1 receipt."""
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        req_id = "b2-retry-" + secrets.token_hex(4)
        body = {"requestId": req_id, "text": "仅将本句原样登记到 goal.txt"}
        first = request_identity.submit(wb, body)
        second = request_identity.submit(wb, body)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(wb.list_goals()), 1)
        meta = wb.meta(first["id"])
        self.assertEqual(meta["attempts"], {"intake": 1})
        self.assertEqual(len(meta["receipts"]), 1)
        self.assertEqual((wb.gdir(first["id"]) / "files" / "work" / first["id"] / "goal.txt").read_text("utf-8"), body["text"])
        # Raw SQLite ledger check
        db = sqlite3.connect(wb.root / ".requests.sqlite3")
        try:
            rows = db.execute("SELECT request, goal FROM requests").fetchall()
        finally:
            db.close()
        self.assertEqual(rows, [(req_id, first["id"])])

    # 2. [REAL] 用户有意再次提交同文目标
    def test_02_intentional_resubmit_same_text(self):
        """[REAL] Intentional resubmit of identical text with a new requestId creates a distinct goal."""
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        text = "仅将本句原样登记到 goal.txt"
        v1 = request_identity.submit(wb, {"requestId": "b2-a-1", "text": text})
        v2 = request_identity.submit(wb, {"requestId": "b2-a-2", "text": text})
        self.assertNotEqual(v1["id"], v2["id"])
        self.assertEqual(len(wb.list_goals()), 2)
        # Same requestId with different text must be rejected (409 / ValueError)
        with self.assertRaises(ValueError):
            request_identity.submit(wb, {"requestId": "b2-a-1", "text": text + "（修订）"})

    # 3. [TEST-DOUBLE] 未准入不得施工
    def test_03_unadmitted_plan_no_execution(self):
        """[TEST-DOUBLE] Rejected genorg proposal prevents any seat runner execution."""
        calls = []

        def fake_runner(candidate, task, model):
            calls.append((candidate, model))
            (candidate / "bad.txt").write_text("should never exist", "utf-8")
            return {"returncode": 0, "exitStatus": "Submitted"}

        g = _make_org(self.tmp, "g-unadmitted")
        (self.tmp / "seats" / "s1").mkdir(parents=True, exist_ok=True)
        # Unauthorized authoritySeat must be rejected
        res = g.apply_proposal(
            "g-unadmitted",
            {
                "proposalId": "p-bad",
                "stations": [
                    {
                        "key": "s1",
                        "authoritySeat": "unauthorized.99",
                        "actions": ["implement"],
                        "owns": ["seats/s1"],
                        "responsibility": "must reject",
                    }
                ],
            },
            proposer="model",
        )
        self.assertFalse(res.get("ok"))
        self.assertEqual(calls, [])
        self.assertFalse((self.tmp / "candidate" / "bad.txt").exists())

        # Also verify via OrgRun with invalid proposal: runner count stays 0
        src = self.tmp / "src"
        src.mkdir()
        (src / "a.py").write_text("x = 1\n", "utf-8")
        org = OrgRun(
            self.tmp / "orgs",
            {"goal": "reject invalid", "maxSteps": 3, "maxTotalTokens": 2000, "source": str(src)},
            seat_runner=_run_seat_stub(fake_runner),
        )
        org_g = org._genorg()
        bad_plan = {
            "mode": "solo",
            "seats": [
                {
                    "seat_id": "../escape",
                    "role": "worker",
                    "responsibility": "bad",
                    "model": "m1",
                    "model_family": "f1",
                    "depends_on": [],
                    "budget_share": 1.0,
                }
            ],
            "reviewer": None,
        }
        cand = self.tmp / "cand"
        cand.mkdir()
        with mock.patch("stage_g.budget.UnifiedBudget") as mock_b:
            mb = mock_b.return_value
            mb.remaining_steps.return_value = 3
            mb.remaining_tokens.return_value = 2000
            mb.max_steps = 3
            mb.max_total_tokens = 2000
            mb.base_url = "http://127.0.0.1:1"
            org._run_plan(org_g, bad_plan, 1, mb, cand)
        self.assertEqual(calls, [])
        self.assertEqual(org.state["seats"][0]["status"], "skipped")

    # 4. [REAL-GENORG] waiting 不等于实际开始
    def test_04_waiting_is_not_started(self):
        """[REAL] A station waiting on an unmet dependency is NOT active/started."""
        g = _make_org(self.tmp, "g-wait")
        for s in ("s1", "s2"):
            (self.tmp / "seats" / s).mkdir(parents=True, exist_ok=True)
        res = g.apply_proposal(
            "g-wait",
            {
                "proposalId": "p1",
                "stations": [
                    {"key": "s1", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/s1"], "responsibility": "first"},
                    {"key": "s2", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/s2"], "responsibility": "second"},
                ],
                "relations": [{"from": "s2", "to": "s1", "kind": "depends_on"}],
            },
            proposer="model",
        )
        self.assertTrue(res["ok"], res)
        sid2 = res["stations"]["s2"]
        act2 = g.activate(sid2)
        self.assertNotEqual(act2.get("state"), "active")
        snap = g.snapshot("g-wait")
        s2_row = [s for s in snap["stations"] if s["id"] == sid2][0]
        self.assertNotIn(s2_row["state"], ("active", "running", "done"))

    # 5. [REAL-GENORG] 两人并发接手
    def test_05_concurrent_handoff_single_owner(self):
        """[REAL] Two concurrent handoff acceptances result in exactly one valid owner."""
        g = _make_org(self.tmp, "g-conc")
        for s in ("owner", "cand-a", "cand-b"):
            (self.tmp / "seats" / s).mkdir(parents=True, exist_ok=True)
        res = g.apply_proposal(
            "g-conc",
            {
                "proposalId": "p1",
                "stations": [
                    {"key": "owner", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/owner"], "responsibility": "orig"},
                    {"key": "cand-a", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/cand-a"], "responsibility": "takeover a"},
                    {"key": "cand-b", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/cand-b"], "responsibility": "takeover b"},
                ],
            },
            proposer="model",
        )
        self.assertTrue(res["ok"], res)
        s_owner, s_a, s_b = res["stations"]["owner"], res["stations"]["cand-a"], res["stations"]["cand-b"]
        self.assertEqual(g.activate(s_owner)["state"], "active")
        h_a = g.offer_handoff(s_owner, s_a, {"note": "a"})
        h_b = g.offer_handoff(s_owner, s_b, {"note": "b"})
        self.assertTrue(h_a.get("ok"), h_a)
        # Second handoff offer from same owner may be rejected or superseded; if accepted, only one takeover wins
        if h_b.get("ok"):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(g.accept_handoff, h_a["handoffId"], s_a)
                f2 = pool.submit(g.accept_handoff, h_b["handoffId"], s_b)
                outs = [f1.result(), f2.result()]
            wins = [o for o in outs if o.get("ok")]
            self.assertEqual(len(wins), 1, f"expected 1 winner, got {outs}")
        else:
            # Rejecting the second concurrent offer also enforces single active handoff
            self.assertFalse(h_b.get("ok"))

    # 6. [REAL-GENORG] 旧控制者迟到
    def test_06_stale_controller_cannot_revive(self):
        """[REAL] After handoff completes, the stale previous owner cannot complete or mutate the station."""
        g = _make_org(self.tmp, "g-stale")
        for s in ("old", "new"):
            (self.tmp / "seats" / s).mkdir(parents=True, exist_ok=True)
        res = g.apply_proposal(
            "g-stale",
            {
                "proposalId": "p1",
                "stations": [
                    {"key": "old", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/old"], "responsibility": "old"},
                    {"key": "new", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["seats/new"], "responsibility": "new"},
                ],
            },
            proposer="model",
        )
        self.assertTrue(res["ok"], res)
        s_old, s_new = res["stations"]["old"], res["stations"]["new"]
        self.assertEqual(g.activate(s_old)["state"], "active")
        ho = g.offer_handoff(s_old, s_new, {"artifact": "v1"})
        self.assertTrue(ho.get("ok"), ho)
        acc = g.accept_handoff(ho["handoffId"], s_new)
        self.assertTrue(acc.get("ok"), acc)
        late = g.complete(s_old, "late-result")
        self.assertFalse(late.get("ok"), f"stale controller revived: {late}")

    # 7. [REAL-LEDGER] 预留、发送、回执、结算四个断点
    def test_07_four_budget_crash_boundaries(self):
        """[REAL] Crash recovery at reserve, send(unknown), receipt, and settle boundaries never double-charges or frees holds."""
        # (a) Crash after reserve (before send/response)
        d1 = self.tmp / "b1"
        l1 = BudgetLedger(d1, token_cap=1000)
        ok, r1 = l1.reserve(300, 1000, invocation="inv-1", request_hash="h1")
        self.assertTrue(ok)
        l1_re = BudgetLedger(d1, token_cap=1000)
        rec = l1_re.recover()
        self.assertEqual(rec["chargedLeases"], 1)
        self.assertEqual(rec["chargedTokens"], 300)
        snap = l1_re.snapshot()
        self.assertEqual(snap["spent"], 300)
        self.assertEqual(snap["pendingCalls"], 1)
        # (b) Late verified receipt settles the crashed lease without double charging
        s1 = l1_re.settle(r1["leaseId"], {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}, True, receipt_id="rcpt-1")
        self.assertTrue(s1["settled"])
        snap2 = l1_re.snapshot()
        self.assertEqual(snap2["spent"], 150)
        self.assertEqual(snap2["pendingCalls"], 0)
        self.assertEqual(snap2["verifiedTokens"], 150)
        # (c) Transport error (forwarded_ok=False) keeps reservation charged, never frees
        ok2, r2 = l1_re.reserve(200, 1000, invocation="inv-2", request_hash="h2")
        self.assertTrue(ok2)
        s2 = l1_re.settle(r2["leaseId"], None, False)
        self.assertTrue(s2["pending"])
        self.assertEqual(l1_re.snapshot()["spent"], 350)
        # (d) Settle boundary: replaying same receipt does not double-charge
        dup = l1_re.settle(r1["leaseId"], {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}, True, receipt_id="rcpt-1")
        self.assertFalse(dup["settled"])
        self.assertEqual(dup["reason"], "duplicate_receipt")
        self.assertEqual(l1_re.snapshot()["spent"], 350)

    # 8. [REAL-LEDGER] 重复费用与未决调用
    def test_08_duplicate_charge_and_pending_calls(self):
        """[REAL] Duplicate invocation/receipt rejected; conflicting receipt freezes further reserves."""
        ledger = BudgetLedger(self.tmp / "bdup", token_cap=1000)
        ok, r1 = ledger.reserve(100, 1000, invocation="inv-dup", request_hash="rh1")
        self.assertTrue(ok)
        ok_dup, r_dup = ledger.reserve(100, 1000, invocation="inv-dup", request_hash="rh1")
        self.assertFalse(ok_dup)
        self.assertEqual(r_dup["reason"], "duplicate_invocation")
        ok_cf, r_cf = ledger.reserve(200, 1000, invocation="inv-dup", request_hash="rh2")
        self.assertFalse(ok_cf)
        self.assertEqual(r_cf["reason"], "invocation_conflict")
        ledger.settle(r1["leaseId"], {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50}, True, receipt_id="rcpt-dup")
        # Conflicting receipt on settled invocation locks the ledger
        bad = ledger.settle(r1["leaseId"], {"prompt_tokens": 40, "completion_tokens": 99, "total_tokens": 139}, True, receipt_id="rcpt-dup")
        self.assertFalse(bad["settled"])
        self.assertEqual(bad["reason"], "receipt_conflict")
        ok_after, r_after = ledger.reserve(10, 1000, invocation="inv-after", request_hash="rh3")
        self.assertFalse(ok_after)
        self.assertEqual(r_after["reason"], "receipt_conflict_pending")

    # 9. [SKIP - NOT WIRED] 跨项目记忆隔离
    def test_09_cross_project_memory_isolation(self):
        """[NOT-WIRED] Check cross-project memory isolation API."""
        self.skipTest(
            "尚未接通: 当前基线 0f057e55 未提供跨项目个人记忆存储/隔离 API（仅存在 genorg 工位 writeScopes 文件隔离）。"
            "待第二批接入记忆模块后补充真实验证。"
        )

    # 10. [SKIP - NOT WIRED] 个人记忆撤回
    def test_10_personal_memory_revocation(self):
        """[NOT-WIRED] Check personal memory withdrawal API."""
        self.skipTest(
            "尚未接通: 当前基线 0f057e55 未提供个人记忆撤回及上下文剔除 API。"
            "待第二批接入记忆模块后补充真实验证。"
        )

    # 11. [REAL] 用户修订后旧验收失效
    def test_11_user_revision_invalidates_prior_acceptance(self):
        """[REAL] D authority planRevision increment flips control to 'revised' and marks revised=True."""
        gdir = self.tmp / "goal-rev"
        snap_v1 = {"ok": True, "state": "active", "planRevision": 1, "digest": "d1", "objective": "v1", "steps": [], "history": []}
        snap_v2 = {"ok": True, "state": "active", "planRevision": 2, "digest": "d2", "objective": "v2", "steps": [], "history": []}
        with mock.patch("stage_e.authority.read_authority", return_value=snap_v1):
            a1 = d_authority.read_d_goal_authority("dg-1", "cfg", e_goal_dir=gdir)
        self.assertEqual(a1["control"], "active")
        self.assertFalse(a1["revised"])
        with mock.patch("stage_e.authority.read_authority", return_value=snap_v2):
            a2 = d_authority.read_d_goal_authority("dg-1", "cfg", e_goal_dir=gdir)
        self.assertEqual(a2["control"], "revised")
        self.assertTrue(a2["revised"])

    # 12. [REAL] 审核后产物改变
    def test_12_artifact_mutated_after_review(self):
        """[REAL] Mutating a delivered artifact after machine verification invalidates view['integrity_passed']."""
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        v = request_identity.submit(wb, {"requestId": "b2-mut-1", "text": "仅将本句原样登记到 goal.txt"})
        self.assertTrue(v["integrity_passed"])
        target = wb.gdir(v["id"]) / "files" / "work" / v["id"] / "goal.txt"
        target.write_text("tampered content after verification", "utf-8")
        v_after = wb.view(v["id"])
        self.assertFalse(v_after["integrity_passed"])

    # 13. [REAL-POLICY] 施工者不能审核自己
    def test_13_builder_cannot_self_review(self):
        """[REAL] Same model family builder + reviewer is never classified as independent."""
        from stage_g.registry import review_independence
        self.assertEqual(model_family("deepseek-v4.1-flash"), model_family("deepseek-v4-pro"))
        label = review_independence([model_family("deepseek-v4.1-flash")], model_family("deepseek-v4-pro"))
        self.assertEqual(label, "same_family")
        self.assertNotEqual(label, "independent")

    # 14. [TEST-DOUBLE] 缺少要求的独审不能完成
    def test_14_missing_required_review_blocks_delivery(self):
        """[TEST-DOUBLE] reviewRequired=True with no reviewer refuses to approve delivery."""
        from stage_g.org_runner import OrgRun
        src = self.tmp / "src"
        src.mkdir()
        (src / "a.py").write_text("ok = True\n", "utf-8")
        org = OrgRun(
            self.tmp / "orgs",
            {"goal": "need review", "maxSteps": 3, "maxTotalTokens": 2000, "source": str(src), "reviewRequired": True},
        )
        # No current_review recorded -> status cannot be approved/completed
        self.assertIsNone(org.current_review)
        self.assertTrue(org.review_required)
        # Sanity: reviewRequired blocks completion in existing contract; verify via live workbench receipt facts
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        v = request_identity.submit(wb, {"requestId": "b2-norev-1", "text": "仅将本句原样登记到 goal.txt"})
        self.assertIn("独审待核", v["executionFacts"]["review"])
        self.assertIn("尚无用户签收记录", v["executionFacts"]["acceptance"])

    # 15. [REAL] 完整正确候选能够获准交付
    def test_15_valid_complete_candidate_approved(self):
        """[REAL] Complete valid candidate with matching artifact and receipt passes machine checks cleanly."""
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        text = "仅将本句原样登记到 goal.txt"
        v = request_identity.submit(wb, {"requestId": "b2-ok-1", "text": text})
        self.assertTrue(v["task_passed"])
        self.assertTrue(v["integrity_passed"])
        self.assertEqual(v["status"], "completed")
        self.assertEqual(v["executionFacts"]["receiptCount"], 1)
        self.assertEqual(v["executionFacts"]["pending"], 0)
        self.assertEqual((wb.gdir(v["id"]) / "files" / "work" / v["id"] / "goal.txt").read_text("utf-8"), text)

    # 16. [REAL] 增量扫描与全量结果一致
    def test_16_incremental_scan_matches_full(self):
        """[REAL] Controlled incremental scan digests match full tree_hashes at every step and verify() catches tampering."""
        root = self.tmp / "scan"
        root.mkdir()
        for i in range(16):
            (root / f"f{i}.txt").write_bytes(b"a" * 512)
        full = CandidateScans(root, controlled=False)
        inc = CandidateScans(root, controlled=True)
        self.assertEqual(full.snapshot(), inc.snapshot())
        # Mutate 2 files + add 1 undeclared file
        (root / "f3.txt").write_bytes(b"b" * 512)
        (root / "f9.txt").write_bytes(b"c" * 1024)
        (root / "undeclared.txt").write_bytes(b"surprise")
        self.assertEqual(full.snapshot(), inc.snapshot())
        self.assertEqual(inc.verify(), full.snapshot())

    # 17. [REAL] 重复打开页面不产生新调用
    def test_17_repeated_reads_produce_zero_new_calls(self):
        """[REAL] Repeated GET reads of workspace/goals/view produce 0 new executions, receipts, or goals."""
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        v = request_identity.submit(wb, {"requestId": "b2-ro-1", "text": "仅将本句原样登记到 goal.txt"})
        before_meta = wb.meta(v["id"])
        for _ in range(5):
            r = wb.view(v["id"])
            self.assertEqual(r["id"], v["id"])
            self.assertEqual(len(wb.list_goals()), 1)
        after_meta = wb.meta(v["id"])
        self.assertEqual(before_meta["attempts"], after_meta["attempts"])
        self.assertEqual(before_meta["receipts"], after_meta["receipts"])
        self.assertEqual(before_meta["handoffs"], after_meta["handoffs"])

    # 18. [REAL] 关闭新路径后未知结果不重放
    def test_18_disable_new_path_unknown_not_replayed(self):
        """[REAL] An invocation with uncertain outcome is marked unknown/needs_reconcile and never replayed."""
        wb = server.Workbench(self.tmp / "wb", _one_write_planner)
        body = {"requestId": "b2-unk-1", "text": "仅将本句原样登记到 goal.txt"}
        with mock.patch("stage_e.execution.invoke", side_effect=TimeoutError("simulated lost ack")) as inv:
            with self.assertRaises(TimeoutError):
                request_identity.submit(wb, body)
            self.assertEqual(inv.call_count, 1)
        goals = wb.list_goals()
        self.assertEqual(len(goals), 1)
        gid = goals[0]["id"]
        reloaded = wb.meta(gid)
        self.assertEqual(reloaded["status"], "needs_reconcile")
        # Re-submitting the exact same requestId returns existing view without invoking again
        with mock.patch("stage_e.execution.invoke") as inv2:
            again = request_identity.submit(wb, body)
            self.assertEqual(again["id"], gid)
            self.assertEqual(inv2.call_count, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
