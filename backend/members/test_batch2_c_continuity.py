"""Batch 2-C member identity, evidence and lease lifecycle acceptance tests."""
from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from members import LeaseConflict, MemberError, MemberStore

from .fixtures_c import MemberFixture, _race_acquire, _read_store_state


class ContinuityTests(MemberFixture):
    def test_pause_and_seat_change_revoke_old_control(self):
        member = self.member("调岗成员")
        seat_a = self.store.create_seat("seat-a", "岗位甲")
        seat_b = self.store.create_seat("seat-b", "岗位乙")
        appointment = self.store.appoint(
            member["member_id"], seat_a["seat_id"], "project-a", goal_ref="goal-a",
            unit_ref="unit-a", authority_ref="authority-a", scope=("read", "execute"))
        lease = self.store.acquire_control(
            appointment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-seat",
            model_id="model-seat", now=10)
        replacement = self.store.change_seat(
            appointment["assignment_id"], seat_b["seat_id"], authority_ref="authority-seat-change", now=11)
        self.assertEqual(replacement["predecessor_id"], appointment["assignment_id"])
        self.assertIsNone(self.store.current_controller("project-a", "goal-a", "unit-a", now=12))
        with self.assertRaises(LeaseConflict):
            self.store.assert_control(lease, now=12)
        new_lease = self.store.acquire_control(
            replacement["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-seat-new",
            model_id="model-seat-new", now=13)
        self.store.pause_member(member["member_id"], now=14)
        with self.assertRaises(LeaseConflict):
            self.store.assert_control(new_lease, now=15)
        self.assertEqual(self.store.resume_member(member["member_id"])["status"], "active")

    def test_orca_and_stage_e_bridges_require_explicit_assignment_and_real_receipts(self):
        member = self.member("回执成员")
        assignment = self.assignment(member)
        orca_root = self.root
        receipt_dir = orca_root / "resource-receipts"
        receipt_dir.mkdir(parents=True)
        orca_receipt = {"invocationId": "orca-inv-1", "status": "completed",
                        "runtimeId": "runtime-orca", "modelId": "model-orca"}
        (receipt_dir / "orca-inv-1.json").write_text(json.dumps(orca_receipt), encoding="utf-8")
        orca_lease = self.store.acquire_control(
            assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-orca",
            model_id="model-orca")
        import orca.bot_continuity as bot_continuity
        linked_orca = bot_continuity.record_member_duty(
            orca_root, assignment["assignment_id"], "project-a", "goal-a", "unit-a", "orca-inv-1",
            lease=orca_lease)
        self.assertEqual(linked_orca["event_type"], "receipt")
        self.assertEqual(linked_orca["source_system"], "orca")
        replay = bot_continuity.record_member_duty(
            orca_root, assignment["assignment_id"], "project-a", "goal-a", "unit-a", "orca-inv-1",
            lease=orca_lease)
        self.assertEqual(replay["fact_id"], linked_orca["fact_id"])
        (receipt_dir / "orca-inv-1.json").write_text(
            json.dumps({**orca_receipt, "status": "failed"}), encoding="utf-8")
        with self.assertRaises(MemberError):
            bot_continuity.record_member_duty(
                orca_root, assignment["assignment_id"], "project-a", "goal-a", "unit-a", "orca-inv-1",
                lease=orca_lease)
        (receipt_dir / "orca-inv-1.json").write_text(json.dumps(orca_receipt), encoding="utf-8")
        with self.assertRaises(ValueError):
            bot_continuity.record_member_duty(
                orca_root, assignment["assignment_id"], "project-a", "goal-a", "unit-a", "../probe-test",
                lease=orca_lease)

        from stage_e.handoff import record_stage_e_member_facts
        goal_dir = self.root / "stage-e-goal"
        (goal_dir / "runtime" / "receipts").mkdir(parents=True)
        stage_receipt = {"invocationId": "stage-inv-1", "status": "succeeded"}
        (goal_dir / "runtime" / "receipts" / "stage-inv-1.json").write_text(
            json.dumps(stage_receipt), encoding="utf-8")

        class FakeWorkbench:
            def gdir(self, _goal_id):
                return goal_dir

        stage_lease = self.store.acquire_control(
            assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-stage",
            model_id="model-stage")
        result = record_stage_e_member_facts(
            FakeWorkbench(), {"goalId": "goal-a", "receipts": {
                "unit-a": {"unitId": "unit-a", "invocationId": "stage-inv-1"},
                "unit-missing": {"unitId": "unit-missing", "invocationId": "none"},
            }}, self.db_path, "project-a", {"unit-a": assignment["assignment_id"]},
            leases_by_assignment={assignment["assignment_id"]: stage_lease})
        self.assertEqual(len(result["linked"]), 1)
        self.assertEqual(result["skipped"][0]["reason"], "no_explicit_member_assignment")
        history = self.store.history(member["member_id"], "project-a", goal_ref="goal-a")
        self.assertIn("first_action", [f["event_type"] for f in history])
        self.assertIn("receipt", [f["event_type"] for f in history])
        projection = self.store.project_facts(member["member_id"], "project-a", goal_ref="goal-a")
        self.assertEqual(projection["recent_receipt"]["outcome"], "succeeded")

    def test_real_local_runtime_receipts_survive_restart_and_new_task(self):
        import shutil
        from stage_e import execution
        from stage_e.handoff import record_stage_e_member_facts
        from stage_e.planner import RUNTIME_BIN

        if not RUNTIME_BIN.is_file() or not shutil.which("bwrap"):
            self.skipTest("build the local gen-runtime and install bwrap for this real-receipt check")

        member = self.member("真实回执成员")
        assignments = {
            "goal-a": self.assignment(member, project="project-real", goal="goal-a", unit="unit-a"),
        }

        class FakeWorkbench:
            def __init__(self, goals):
                self.goals = goals

            def gdir(self, goal_id):
                return self.goals[goal_id]

        goal_dirs = {}

        def execute_and_link(goal_id, unit_id, assignment):
            goal_dir = self.root / "real-stage-e" / goal_id
            goal_dirs[goal_id] = goal_dir
            workspace = goal_dir / "files"
            workspace.mkdir(parents=True, exist_ok=True)
            lease = self.store.acquire_control(
                assignment["assignment_id"], project_id="project-real", goal_ref=goal_id,
                unit_ref=unit_id, member_id=member["member_id"],
                runtime_id="session-" + goal_id, model_id="fn.text.stats")
            invocation = "member-real-" + goal_id
            receipt = execution.invoke(
                invocation,
                {"capabilityId": "fn.text.stats", "input": {"text": "alpha beta"},
                 "timeoutMs": 30000, "memoryMb": 512},
                workspace, goal_dir / "runtime")
            self.assertEqual(receipt.get("status"), "succeeded", receipt)
            facts = record_stage_e_member_facts(
                FakeWorkbench(goal_dirs),
                {"goalId": goal_id, "receipts": {unit_id: {
                    "unitId": unit_id, "invocationId": invocation}}},
                self.db_path, "project-real", {unit_id: assignment["assignment_id"]},
                leases_by_assignment={assignment["assignment_id"]: lease})
            self.assertEqual(len(facts["linked"]), 1)
            return invocation

        inv_a = execute_and_link("goal-a", "unit-a", assignments["goal-a"])
        self.store.sleep_member(member["member_id"])
        self.store.resume_member(member["member_id"])
        assignments["goal-b"] = self.assignment(
            member, project="project-real", goal="goal-b", unit="unit-b", authority="authority-b")
        inv_b = execute_and_link("goal-b", "unit-b", assignments["goal-b"])
        history = self.store.history(member["member_id"], "project-real")
        receipts = [fact for fact in history if fact["event_type"] == "receipt"]
        self.assertEqual({fact["source_ref"].rsplit("/", 1)[-1] for fact in receipts}, {inv_a, inv_b})
        self.assertEqual({fact["runtime_id"] for fact in receipts}, {"session-goal-a", "session-goal-b"})
        self.assertEqual(self.store.get_member(member["member_id"])["status"], "active")

    def test_stage_e_bridge_late_receipt_cannot_restore_old_control(self):
        from stage_e.handoff import record_stage_e_member_facts

        original = self.member("旧执行者")
        successor = self.member("新执行者")
        old_assignment = self.assignment(original)
        new_assignment = self.assignment(successor)
        old_lease = self.store.acquire_control(
            old_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=original["member_id"], runtime_id="runtime-old",
            model_id="model-old", now=10)
        current = self.store.handoff_control(
            old_lease, new_assignment["assignment_id"], runtime_id="runtime-new",
            model_id="model-new", evidence=self.evidence("host://handoff/late-bridge"), now=11)
        goal_dir = self.root / "late-stage-e"
        receipt_dir = goal_dir / "runtime" / "receipts"
        receipt_dir.mkdir(parents=True)
        raw = json.dumps({"invocationId": "late-stage", "status": "succeeded"}).encode()
        (receipt_dir / "late-stage.json").write_bytes(raw)

        class FakeWorkbench:
            def gdir(self, _goal_id):
                return goal_dir

        linked = record_stage_e_member_facts(
            FakeWorkbench(), {"goalId": "goal-a", "receipts": {
                "unit-a": {"unitId": "unit-a", "invocationId": "late-stage"}}},
            self.db_path, "project-a", {"unit-a": old_assignment["assignment_id"]},
            fences_by_invocation={"late-stage": old_lease["fence"]})
        self.assertEqual(len(linked["linked"]), 1)
        fact = self.store.get_fact(linked["linked"][0]["fact_id"])
        self.assertTrue(fact["late"])
        self.assertEqual(fact["member_id"], original["member_id"])
        self.assertEqual(fact["runtime_id"], "runtime-old")
        self.assertEqual(fact["fence"], old_lease["fence"])
        self.assertEqual(self.store.current_controller("project-a", "goal-a", "unit-a", now=12)["member_id"], current["member_id"])

    def test_project_projection_prefers_active_and_paused_assignments_over_newer_ended(self):
        member = self.member("投影成员")
        newer_ended = self.assignment(member, goal="goal-new-ended", unit="unit-ended", authority="auth-ended", now=20)
        self.store.end_assignment(newer_ended["assignment_id"], reason_ref="finished", now=30)
        older_active = self.assignment(member, goal="goal-current", unit="unit-current", authority="auth-current", now=10)
        projection = self.store.project_facts(member["member_id"], "project-a")
        self.assertEqual(projection["current_task"]["assignment_id"], older_active["assignment_id"])
        db = self.store._connect()
        try:
            db.execute("UPDATE assignments SET status='paused' WHERE assignment_id=?", (older_active["assignment_id"],))
            db.commit()
        finally:
            db.close()
        projection = self.store.project_facts(member["member_id"], "project-a")
        self.assertEqual(projection["current_task"]["assignment_id"], older_active["assignment_id"])
        self.assertEqual(projection["assignment"]["status"], "paused")

    def test_retiring_member_revokes_paused_assignment_and_preserves_history(self):
        member = self.member("待退役成员")
        assignment = self.assignment(member)
        fact = self.fact(assignment, "contribution", "pre-retirement")
        lease = self.store.acquire_control(
            assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-retire",
            model_id="model-retire", now=10)
        self.store.pause_member(member["member_id"], now=11)
        self.assertIsNone(self.store.current_controller("project-a", "goal-a", "unit-a", now=12))
        self.store.retire_member(member["member_id"], now=13)
        self.assertEqual(self.store.get_assignment(assignment["assignment_id"])["status"], "revoked")
        self.assertEqual(self.store.history(member["member_id"], "project-a")[0]["fact_id"], fact["fact_id"])
        retired_ref = "stage-e://goal-a/runtime/receipts/retired"
        retired_bytes = json.dumps({"invocationId": "retired", "status": "succeeded"}).encode()
        with self.assertRaises(LeaseConflict):
            self.store.record_execution_receipt(
                assignment["assignment_id"], lease, source_system="stage-e",
                source_ref=retired_ref, receipt_bytes=retired_bytes,
                evidence=self.evidence(retired_ref, retired_bytes),
                outcome="succeeded", now=14)

    def test_store_reopens_with_persistent_identity_and_rejects_unversioned_schema(self):
        member = self.member("跨进程成员")
        assignment = self.assignment(member)
        fact = self.fact(assignment, "contribution", "reopen")
        reopened = MemberStore(self.db_path)
        self.assertEqual(reopened.get_member(member["member_id"])["member_id"], member["member_id"])
        self.assertEqual(reopened.history(member["member_id"], "project-a")[0]["fact_id"], fact["fact_id"])
        ctx = multiprocessing.get_context("fork")
        results = ctx.Queue()
        process = ctx.Process(target=_read_store_state,
                              args=(str(self.db_path), member["member_id"], "project-a", results))
        process.start()
        persisted = results.get(timeout=10)
        process.join(timeout=10)
        self.assertEqual(process.exitcode, 0)
        self.assertEqual(persisted, (member["member_id"], [fact["fact_id"]]))

        bad_path = self.root / "unversioned.sqlite3"
        db = sqlite3.connect(bad_path)
        db.execute("CREATE TABLE stray (value TEXT)")
        db.commit()
        db.close()
        with self.assertRaises(MemberError):
            MemberStore(bad_path)
        db = sqlite3.connect(bad_path)
        try:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        finally:
            db.close()
        self.assertEqual(tables, ["stray"])

    def test_rejects_unverified_self_report_and_restricts_lease_replay(self):
        member = self.member("边界成员")
        assignment = self.assignment(member)
        with self.assertRaises(MemberError):
            self.store.record_task_fact(
                assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
                unit_ref="unit-a", event_type="receipt", source_system="member-self-report",
                source_ref="self://success", evidence=self.evidence("self://success"), outcome="succeeded")
        with self.assertRaises(MemberError):
            self.store.record_task_fact(
                assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
                unit_ref="unit-a", event_type="receipt", source_system="stage-e",
                source_ref="stage-e://goal-a/runtime/receipts/unverified",
                evidence=self.evidence("stage-e://goal-a/runtime/receipts/unverified"), outcome="succeeded")
        lease = self.store.acquire_control(
            assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-1",
            model_id="model-1", now=10)
        with self.assertRaises(LeaseConflict):
            self.store.acquire_control(
                assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
                unit_ref="unit-a", member_id=member["member_id"], runtime_id="runtime-2",
                model_id="model-2", now=11)
        returned = self.store.return_control(lease, evidence=self.evidence("host://return/1"), now=12)
        self.assertEqual(returned["state"], "returned")
        self.assertIsNone(self.store.current_controller("project-a", "goal-a", "unit-a", now=13))
