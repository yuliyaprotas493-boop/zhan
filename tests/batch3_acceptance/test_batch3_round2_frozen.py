"""Frozen Batch 3 Round 2 independent acceptance samples.

DO NOT modify previously frozen suites:
- tests/batch2_acceptance/test_holdout_suite.py
- tests/batch2_acceptance/test_integration_probes.py
- tests/batch3_acceptance/test_batch3_frozen.py

This file freezes additional acceptance samples for:
- multi-file construction boundaries
- dynamic sub-swarm leadership, temp member scoping & recycling
- rework invalidation semantics
- cross-project collaboration isolation
- core connection lifecycle & close() cleanup
- V9 HTTP formal entrypoint breakpoint honesty
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _has_batch3_core() -> bool:
    try:
        from stage_e import batch3_core  # noqa: F401
        return True
    except ImportError:
        return False


def _has_local_unit() -> bool:
    try:
        from stage_e import batch2_local  # noqa: F401
        return True
    except ImportError:
        return False


class Batch3Round2FrozenSamples(unittest.TestCase):
    """Frozen samples for multi-file, dynamic swarm, rework, cross-project, and V9 breakpoint."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="zhan-b3r2-")
        self.tmp = Path(self._tmp.name)
        os.environ["CONSOLE_DATA_DIR"] = str(self.tmp)
        os.environ["GENAI_SPANS_DB"] = str(self.tmp / "ledger.sqlite3")
        os.environ["STAGE_E_MODEL_ROUTE_FILE"] = ""
        os.environ["STAGE_E_MODEL_ALLOW_PAID"] = "0"

    def tearDown(self):
        self._tmp.cleanup()

    # 1. Multi-file construction must NOT silently pretend to succeed on single-file LocalUnit
    def test_01_multi_file_contract_explicitly_refused_until_supported(self):
        """[REAL] LocalUnit currently supports only result.txt; multi-file contracts must be explicitly refused."""
        if not _has_local_unit():
            self.skipTest("尚未接通: 当前分支无 stage_e.batch2_local")
        from batch2_protocol import digest, scope
        from stage_e.batch2_local import LocalUnit

        refs = {}

        def store(kind, val):
            r = digest([kind, val])
            refs[r] = val
            return r

        host = LocalUnit(
            self.tmp / "mf",
            authorize=lambda k, r, op, d: True,
            store=store,
            resolve=refs.__getitem__,
            policy=lambda k, d: [],
            authenticate=lambda rec: True,
            family=lambda m: "fam-a",
            step_cap=5,
        )
        key = {
            "org_id": "o1",
            "project_id": "p1",
            "goal_id": "g-mf",
            "revision": 1,
            "unit_id": "u1",
            "attempt_id": "1",
            "invocation_id": "inv-mf-1",
        }
        asg = store("asg", {**key, "assignment_id": "a1", "runtime_id": "r1", "model_id": "m1"})
        contract = store(
            "contract",
            {
                "scope": scope(key),
                "outputs": ["src/a.py", "src/b.py"],
                "checks": {"content": ["sha256"]},
                "clauses": {"content": {"text": "multi file"}},
                "expected_sha256": hashlib.sha256(b"x").hexdigest(),
                "policy_version": 1,
                "materials": [],
                "max_chars": 1000,
                "review_required": True,
            },
        )
        with self.assertRaises(Exception):
            host.run(key, contract, asg, "m1")
        self.assertFalse((host.folder(key) / "candidate").exists())

    # 2. Dynamic sub-swarm: leader cannot self-review swarm output (verification contract)
    def test_02_swarm_leader_cannot_review_own_swarm(self):
        """[REAL] A swarm leader listed in workers is blocked from approving the swarm candidate."""
        try:
            from verification import Candidate, Evidence, GoalVersion, Review, evaluate
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 verification 模块")
        goal = GoalVersion(1, {"c1": {"text": "deliver feature", "constraints": []}})
        cand = Candidate(
            "swarm-cand",
            1,
            {"a.py": "a" * 64, "b.py": "b" * 64},
            workers=(
                {"member": "lead-1", "instance": "i-lead", "family": "fam-x"},
                {"member": "temp-1", "instance": "i-tmp", "family": "fam-y"},
            ),
        )
        ev = Evidence("c1", "test", "ref-1", cand.digest, True)
        self_review = Review({"member": "lead-1", "instance": "i-lead", "family": "fam-z"}, 1, cand.digest, ("c1",), goal.clause_hashes)
        verdict = evaluate(goal, cand, [ev], self_review)
        self.assertFalse(verdict["deliverable"], "swarm leader must not self-approve swarm output")

    # 3. Rework: revising one clause invalidates only affected review, preserving unaffected evidence check
    def test_03_rework_partial_invalidation_keeps_unaffected_clause(self):
        """[REAL] Revising clause c2 invalidates c2 review while preserving c1 clause hash validity."""
        try:
            from verification import Candidate, Evidence, GoalVersion, Review, evaluate
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 verification 模块")
        g1 = GoalVersion(1, {"c1": {"text": "keep", "constraints": []}, "c2": {"text": "old", "constraints": []}})
        g2 = GoalVersion(2, {"c1": {"text": "keep", "constraints": []}, "c2": {"text": "new", "constraints": []}})
        cand = Candidate("rework-cand", 2, {"out.txt": "c" * 64}, workers=({"member": "w1", "instance": "iw1", "family": "fam-x"},))
        evs = [
            Evidence("c1", "test", "ref-c1", cand.digest, True),
            Evidence("c2", "test", "ref-c2", cand.digest, True),
        ]
        stale_rev = Review({"member": "r1", "instance": "ir1", "family": "fam-y"}, 1, cand.digest, ("c1", "c2"), g1.clause_hashes)
        verdict = evaluate(g2, cand, evs, stale_rev)
        self.assertFalse(verdict["deliverable"], "stale review covering old c2 must not pass g2")
        self.assertEqual(g1.clause_hashes["c1"], g2.clause_hashes["c1"])
        self.assertNotEqual(g1.clause_hashes["c2"], g2.clause_hashes["c2"])

    # 4. Cross-project collaboration: temp member assignment cannot cross projects silently
    def test_04_cross_project_member_assignment_rejected(self):
        """[REAL] MemberPort must deny acquire when assignment_ref project_id mismatches request key."""
        try:
            from members.port import build_port
        except ImportError:
            self.skipTest("尚未接通: 当前分支无 members.port")
        from batch2_protocol import digest

        refs = {}

        def store(kind, val):
            r = digest([kind, val])
            refs[r] = val
            return r

        port = build_port(root=self.tmp / "m-xp", deps={"store": store, "resolve": refs.__getitem__, "model_family": lambda m: "fam-a"})
        reg = port.registry("org-1")
        mid = reg.create_member("w1", "engineering")["member_id"]
        reg.activate_member(mid)
        asg = reg.assign_task(mid, "proj-alpha", "g-1", unit_ref="u1", authority_ref="host")
        key_beta = {
            "org_id": "org-1",
            "project_id": "proj-beta",
            "goal_id": "g-1",
            "revision": 1,
            "unit_id": "u1",
            "attempt_id": "1",
            "invocation_id": "inv-xp-1",
        }
        asg_ref = store("asg", {**key_beta, "project_id": "proj-alpha", "assignment_id": asg["assignment_id"], "runtime_id": "r1", "model_id": "m1"})
        resp = port.handle({"v": "zhan.batch2.v1", "op": "acquire", "key": key_beta, "data": {"member_id": mid, "assignment_ref": asg_ref, "expected_epoch": 0}})
        self.assertNotEqual(resp["status"], "ok", f"cross-project acquire must be denied: {resp}")

    # 5. V9 formal HTTP entrypoint must NOT silently claim liveDispatch=true
    def test_05_v9_http_entrypoint_live_dispatch_remains_false(self):
        """[REAL] stage_e.routes GET /api/stage-e/integration reports liveDispatch=false when unconfigured."""
        from stage_e import routes, server
        from stage_e.orchestrator import Workbench

        wb = Workbench(self.tmp / "wb")
        code, body, _kind = routes.get(wb, "/api/stage-e/integration")
        self.assertEqual(code, 200)
        self.assertFalse(body.get("liveDispatch", False))
        self.assertEqual(body.get("state"), "not_configured")

    # 6. Pending future sample: real cross-project multi-file swarm e2e on dev/batch3-core
    def test_06_multi_file_swarm_end_to_end_pending(self):
        """[PENDING] Awaits Batch 3 multi-file capability + real cross-family reviewer + V9 wiring."""
        self.skipTest(
            "尚未接通: 当前 batch3_core (e40aa9f) 仅支持单文件 result.txt 确定性文本写入，"
            "尚未扩展为多文件施工与默认 V9 HTTP 派发。"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
