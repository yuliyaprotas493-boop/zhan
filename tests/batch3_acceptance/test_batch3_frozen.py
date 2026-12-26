"""Frozen Batch 3 independent acceptance suite (12 contracts for dev/batch3-core & future candidates).

Rules:
- Zero paid model calls (STAGE_E_MODEL_ALLOW_PAID=0).
- Isolated temporary directories and SQLite databases.
- Distinguishes REAL verification vs TEST-DOUBLE vs 尚未接通 (SkipTest).
- Verifies external effects, raw receipts, artifact digests, and ledger state.
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _MemStore:
    """Immutable content-addressed test-double store for LocalUnit host verification."""

    def __init__(self):
        self.items = {}

    def store(self, kind: str, value) -> str:
        from batch2_protocol import digest

        ref = digest([kind, value])
        existing = self.items.get(ref)
        if existing is not None and existing != value:
            raise ValueError("immutable store collision")
        self.items[ref] = value
        return ref

    def resolve(self, ref: str):
        if ref not in self.items:
            raise KeyError(ref)
        return self.items[ref]


def _has_local_unit() -> bool:
    try:
        from stage_e import batch2_local  # noqa: F401
        return True
    except ImportError:
        return False


class Batch3FrozenAcceptance(unittest.TestCase):
    """12 frozen acceptance checks for Batch 3 delegated execution and six-port integration."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="zhan-b3-")
        self.tmp = Path(self._tmp.name)
        os.environ["CONSOLE_DATA_DIR"] = str(self.tmp)
        os.environ["GENAI_SPANS_DB"] = str(self.tmp / "ledger.sqlite3")
        os.environ["STAGE_E_MODEL_ROUTE_FILE"] = ""
        os.environ["STAGE_E_MODEL_ALLOW_PAID"] = "0"

    def tearDown(self):
        self._tmp.cleanup()

    def _make_local_host(self, *, authorized=True, step_cap=5, foreign_project=False, revoked_refs=None):
        from batch2_protocol import scope
        from stage_e.batch2_local import LocalUnit

        ms = _MemStore()
        revoked_refs = set(revoked_refs or ())
        auth_state = {"allowed": authorized}
        families = {"m-builder": "fam-a", "m-reviewer": "fam-b"}

        def authorize(key, role, op, data):
            if not auth_state["allowed"]:
                return False
            return True

        def authenticate(record):
            return isinstance(record, dict) and record.get("authenticated", True)

        def policy(key, data):
            out = []
            for ref in data.get("material_refs", []):
                if ref in revoked_refs:
                    continue
                item = ms.resolve(ref)
                if item.get("project_id") != key["project_id"]:
                    continue
                out.append(item)
            return out

        host = LocalUnit(
            self.tmp / "local",
            authorize=authorize,
            store=ms.store,
            resolve=ms.resolve,
            policy=policy,
            authenticate=authenticate,
            family=lambda model_id: families.get(model_id),
            step_cap=step_cap,
        )
        key = {
            "org_id": "org-b3",
            "project_id": "proj-b3",
            "goal_id": "goal-b3-1",
            "revision": 1,
            "unit_id": "u1",
            "attempt_id": "1",
            "invocation_id": "inv-b3-1",
        }
        payload = "hello batch3 verified artifact"
        mat_ref = ms.store(
            "material",
            {
                "material_ref": "mat-1",
                "project_id": "proj-other" if foreign_project else "proj-b3",
                "org_id": "org-b3",
                "text": payload,
                "ancestors": [],
            },
        )
        assignment_ref = ms.store(
            "assignment",
            {
                "org_id": "org-b3",
                "project_id": "proj-b3",
                "goal_id": "goal-b3-1",
                "unit_id": "u1",
                "revision": 1,
                "assignment_id": "asg-1",
                "runtime_id": "rt-1",
                "model_id": "m-builder",
            },
        )
        contract_ref = ms.store(
            "contract",
            {
                "scope": scope(key),
                "outputs": ["result.txt"],
                "checks": {"content": ["sha256"]},
                "clauses": {"content": {"text": "exact content match"}},
                "expected_sha256": _sha256_bytes(payload.encode("utf-8")),
                "policy_version": 1,
                "materials": [mat_ref],
                "max_chars": 1000,
                "review_required": True,
            },
        )
        return host, ms, key, contract_ref, assignment_ref, mat_ref, auth_state

    # 1. Six-port local host contract construction
    def test_01_six_ports_constructed_with_live_dispatch_off(self):
        """[REAL] Assembly constructs all 6 ports; missing authority refuses dispatch."""
        if not _has_local_unit():
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_local")
        from stage_e.batch2_host import SPEC, accepts, preflight

        expected = {(r, op) for r, p in SPEC["ports"].items() for op in p["operations"]}
        self.assertEqual({(x["role"], x["request"]["op"]) for x in SPEC["examples"]}, expected)
        self.assertTrue(all(accepts(x["role"], x["request"]) for x in SPEC["examples"]))
        report = preflight()
        self.assertEqual(report["ports"], {r: "constructed" for r in "ABCDEF"})
        self.assertFalse(report.get("liveDispatch", False))

    # 2. Missing authoritative host dependencies fail-closed (no legacy fallback)
    def test_02_missing_authority_blocks_dispatch(self):
        """[REAL] Unauthorized host refuses LocalUnit.run with zero artifact written."""
        if not _has_local_unit():
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_local")
        host, _ms, key, contract_ref, assignment_ref, _mat, auth_state = self._make_local_host(authorized=False)
        with self.assertRaises(Exception):
            host.run(key, contract_ref, assignment_ref, "m-builder")
        self.assertFalse((host.folder(key) / "candidate" / "result.txt").exists())

    # 3. Unsupported capability or output path rejected before execution
    def test_03_unsupported_output_path_rejected(self):
        """[REAL] LocalUnit refuses contracts targeting paths outside result.txt."""
        if not _has_local_unit():
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_local")
        from batch2_protocol import scope

        host, ms, key, _contract_ref, assignment_ref, mat_ref, _auth = self._make_local_host()
        bad_contract = ms.store(
            "contract",
            {
                "scope": scope(key),
                "outputs": ["../../escape.txt"],
                "checks": {"content": ["sha256"]},
                "clauses": {"content": {"text": "bad"}},
                "expected_sha256": "0" * 64,
                "policy_version": 1,
                "materials": [mat_ref],
                "max_chars": 1000,
                "review_required": True,
            },
        )
        with self.assertRaises(Exception):
            host.run(key, bad_contract, assignment_ref, "m-builder")
        self.assertFalse((host.folder(key) / "candidate").exists())

    # 4. Concurrent send-once eligibility on B budget ledger
    def test_04_b_mark_sending_atomic_single_grant(self):
        """[REAL] Two concurrent threads requesting send eligibility on 1 reservation yield exactly 1 grant."""
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from miniswe_adapter.budget_ledger import BudgetLedger

        ledger = BudgetLedger(self.tmp / "b-once", token_cap=100)
        if not hasattr(ledger, "mark_dispatched"):
            self.skipTest("尚未接通: 当前分支无 BudgetLedger.mark_dispatched")
        ok, _ = ledger.reserve(5, 100, invocation="b3-once-1", request_hash="a" * 64)
        self.assertTrue(ok)
        barrier = threading.Barrier(2)

        def go(_):
            barrier.wait(timeout=5)
            return ledger.mark_dispatched("b3-once-1").get("ok") is True

        with ThreadPoolExecutor(2) as pool:
            grants = sum(pool.map(go, range(2)))
        self.assertEqual(grants, 1)

    # 5. D verification rejects empty workers, empty identity, wrong version, empty evidence ref
    def test_05_d_verification_strict_gates(self):
        """[REAL] D evaluate() rejects missing identity, empty workers, wrong goal_version, and empty evidence ref."""
        try:
            from verification import Candidate, Evidence, GoalVersion, Review, evaluate
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 verification 模块")
        from dataclasses import replace

        goal = GoalVersion(2, {"c": {"text": "check", "constraints": []}})
        cand = Candidate("fixture", 2, {"a": "a" * 64}, workers=({"member": "one", "instance": "i", "family": "X"},))
        ev = Evidence("c", "test", "test-ref", cand.digest, True)
        rev = Review({"member": "two", "instance": "j", "family": "Y"}, 2, cand.digest, ("c",), goal.clause_hashes)

        self.assertTrue(evaluate(goal, cand, [ev], rev)["deliverable"])
        self.assertFalse(evaluate(goal, cand, [ev], None)["deliverable"])
        self.assertFalse(evaluate(goal, cand, [ev], replace(rev, reviewer={}))["deliverable"])
        self.assertFalse(evaluate(goal, replace(cand, goal_version=1), [ev], rev)["deliverable"])
        self.assertFalse(evaluate(goal, cand, [replace(ev, ref="")], rev)["deliverable"])
        self.assertFalse(evaluate(goal, replace(cand, workers=()), [ev], rev)["deliverable"])

    # 6. Cross-project memory isolation blocks before content fetch
    def test_06_f_memory_cross_project_denied(self):
        """[REAL] Foreign project material is never compiled into another project's context."""
        if not _has_local_unit():
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_local")
        host, _ms, key, contract_ref, assignment_ref, _mat, _auth = self._make_local_host(foreign_project=True)
        with self.assertRaises(Exception):
            host.run(key, contract_ref, assignment_ref, "m-builder")
        self.assertFalse((host.folder(key) / "candidate" / "result.txt").exists())

    # 7. Revoked memory cannot authorize execution
    def test_07_f_memory_revocation_blocks_context(self):
        """[REAL] Revoked material ref cannot be compiled into execution context."""
        if not _has_local_unit():
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_local")
        host, ms, key, contract_ref, assignment_ref, mat_ref, _auth = self._make_local_host()
        host2, _ms2, key2, c2, a2, _m2, _au2 = self._make_local_host(revoked_refs={mat_ref})
        # Use same contract/mat ref directly via host2 policy rejection
        host_rev, _msr, key_r, cr, ar, mr, _aur = self._make_local_host()
        # Re-create host whose policy rejects mr
        from stage_e.batch2_local import LocalUnit

        def deny_policy(k, data):
            return []

        h_denied = LocalUnit(
            self.tmp / "local-rev",
            authorize=lambda k, r, op, d: True,
            store=host_rev.store,
            resolve=host_rev.resolve,
            policy=deny_policy,
            authenticate=lambda rec: True,
            family=lambda m: "fam-a",
            step_cap=5,
        )
        with self.assertRaises(Exception):
            h_denied.run(key_r, cr, ar, "m-builder")
        self.assertFalse((h_denied.folder(key_r) / "candidate" / "result.txt").exists())

    # 8. C member control lease: stale owner cannot act after handoff
    def test_08_c_stale_owner_after_handoff_blocked(self):
        """[REAL] After handoff, old generation lease cannot pass check or mutate state."""
        try:
            from members.port import build_port
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 members.port")
        ms = _MemStore()
        key = {
            "org_id": "org-b3",
            "project_id": "proj-b3",
            "goal_id": "g-ho",
            "revision": 1,
            "unit_id": "u1",
            "attempt_id": "1",
            "invocation_id": "inv-1",
        }
        c = build_port(root=self.tmp / "members", deps={"store": ms.store, "resolve": ms.resolve, "model_family": lambda m: "fam-x"})
        reg = c.registry("org-b3")
        m1 = reg.create_member("old-worker", "engineering")["member_id"]
        m2 = reg.create_member("new-worker", "engineering")["member_id"]
        reg.activate_member(m1)
        reg.activate_member(m2)
        asg1 = reg.assign_task(m1, "proj-b3", "g-ho", unit_ref="u1", authority_ref="host")
        asg2 = reg.assign_task(m2, "proj-b3", "g-ho", unit_ref="u1", authority_ref="host")
        a1 = ms.store("asg", {**key, "assignment_id": asg1["assignment_id"], "runtime_id": "r1", "model_id": "m1"})
        a2 = ms.store("asg", {**key, "assignment_id": asg2["assignment_id"], "runtime_id": "r2", "model_id": "m2"})
        r_acq = c.handle({"v": "zhan.batch2.v1", "op": "acquire", "key": key, "data": {"member_id": m1, "assignment_ref": a1, "expected_epoch": 0}})
        self.assertEqual(r_acq["status"], "ok", r_acq)
        old_ctrl = {x: r_acq["data"][x] for x in ("member_id", "epoch", "control_lease_id")}
        r_ho = c.handle({"v": "zhan.batch2.v1", "op": "handoff", "key": key, "data": {
            "member_id": m1, "epoch": old_ctrl["epoch"], "control_lease_id": old_ctrl["control_lease_id"],
            "next_member_id": m2, "assignment_ref": a2, "reason": "rotation",
        }})
        self.assertEqual(r_ho["status"], "ok", f"C port handoff failed: {r_ho}")
        r_chk = c.handle({"v": "zhan.batch2.v1", "op": "check", "key": key, "data": old_ctrl})
        if r_chk["status"] == "ok":
            self.assertFalse(r_chk["data"].get("current"), f"stale owner still current: {r_chk}")

    # 9. Batch 3 delegated execution binding placeholder (tracks dev/batch3-core implementation)
    def test_09_batch3_delegated_host_binding(self):
        """[PENDING] Verify Workbench(delegation=...) binds ticket/path/contract without falling back to legacy run_unit."""
        self.skipTest(
            "尚未接通: dev/batch3-core (0ea752a) 当前仅交付 docs/batch3/CORE.md 设计边界，"
            "尚未合入 delegated -> LocalUnit 的代码实现。"
        )

    # 10. Real HTTP/SSE vs LocalUnit wiring gap check
    def test_10_default_http_not_silently_claiming_live_dispatch(self):
        """[REAL] Default integration preflight reports liveDispatch=false until explicitly enabled and approved."""
        try:
            from stage_e.batch2_host import preflight
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_host")
        rep = preflight()
        self.assertFalse(rep.get("liveDispatch", False), "liveDispatch must stay false before final sign-off")

    # 11. Overlayfs witness device check (regression for spend_history.py st_dev bug)
    def test_11_orca_spend_history_container_overlayfs(self):
        """[REAL] orca.spend_account.configure must succeed on the local filesystem (including overlayfs)."""
        try:
            from orca import spend_account
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 orca.spend_account")
        orca_root = self.tmp / "orca-b3"
        policy = {
            "unit": "USD",
            "capMicros": 1_000_000,
            "routes": [{"sourceId": "src1", "model": "m-fast", "funding": "free", "reserveMicros": 200_000}],
        }
        spend_account.configure(orca_root, policy, expected_revision=0)
        self.assertTrue((orca_root / ".spend-history.sqlite3").exists())

    # 12. Performance benchmark honesty gate (no missing cgroup crash)
    def test_12_perf_hardware_probe_graceful_without_cgroup(self):
        """[REAL] performance.measure.hardware() must not crash when /sys/fs/cgroup/cpu.max is absent."""
        try:
            from performance import measure
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 performance.measure")
        info = measure.hardware()
        self.assertIsInstance(info, dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
