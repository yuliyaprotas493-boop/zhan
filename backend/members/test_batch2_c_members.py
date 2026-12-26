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


class Batch2CMembersTests(MemberFixture):
    def test_identity_survives_process_model_and_task_change_then_retirement(self):
        member = self.member("固定研发成员")
        original_id = member["member_id"]
        assignment_a = self.assignment(member)
        source_ref = "stage-e://goal-a/runtime/receipts/a1"
        receipt_bytes = json.dumps({"invocationId": "a1", "status": "succeeded"}).encode()
        lease_a = self.store.acquire_control(
            assignment_a["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=original_id, runtime_id="runtime-before-stop",
            model_id="model-v1", now=9)
        first = self.store.record_execution_receipt(
            assignment_a["assignment_id"], lease_a, source_system="stage-e",
            source_ref=source_ref, receipt_bytes=receipt_bytes,
            evidence=self.evidence(source_ref, receipt_bytes),
            outcome="succeeded", occurred_at=10, now=11)
        self.fact(assignment_a, "contribution", "a1-contribution",
                  details={"artifact_ref": "artifact://goal-a/output"})
        inherited = self.store.propose_experience(
            original_id, "project-a", method="任务前核验输入",
            applies_to=["input-validation"], conditions="任务 A 类输入",
            counterexamples="", outcome="useful", evidence=self.evidence(source_ref, receipt_bytes),
            model_scope="model-v1", confidence_bps=6000)
        reviewer = self.member("独立经验审查者")
        reviewer_assignment = self.assignment(reviewer, scope=("read", "review"))
        target = self.store.experience_review_target(inherited["experience_id"])
        review_fact = self.reviewer_fact(reviewer_assignment, **target)
        self.store.review_experience(inherited["experience_id"], reviewer["member_id"],
                                     decision="confirm", review_fact_id=review_fact["fact_id"])
        self.store.sleep_member(original_id)
        self.assertEqual(self.store.get_member(original_id)["status"], "dormant")
        self.assertIsNone(self.store.current_controller("project-a", "goal-a", "unit-a"))
        self.store.resume_member(original_id)

        # A new task, runtime and model are explicitly bound to the same stable member.
        assignment_b = self.assignment(member, goal="goal-b", unit="unit-b", authority="authority-b")
        next_lease = self.store.acquire_control(
            assignment_b["assignment_id"], project_id="project-a", goal_ref="goal-b",
            unit_ref="unit-b", member_id=original_id, runtime_id="runtime-after-restart",
            model_id="model-v2", now=50)
        self.assertEqual(next_lease["member_id"], original_id)
        self.assertEqual(next_lease["model_id"], "model-v2")
        self.assertEqual(self.store.list_experiences(original_id, "project-a", model_id="model-v1")[0]["experience_id"], inherited["experience_id"])
        self.assertEqual(self.store.list_experiences(original_id, "project-a", model_id="model-v2"), [])
        self.assertEqual(self.store.get_member(original_id)["member_id"], original_id)
        first_actions = [f for f in self.store.history(original_id, "project-a", goal_ref="goal-a")
                         if f["event_type"] == "first_action"]
        self.assertEqual(first["event_type"], "receipt")
        self.assertEqual(first_actions[0]["source_ref"], source_ref)
        projection = self.store.project_facts(original_id, "project-a", goal_ref="goal-a")
        self.assertEqual(projection["first_actual_action"]["source_ref"], "stage-e://goal-a/runtime/receipts/a1")

        self.store.retire_member(original_id)
        self.assertEqual(self.store.get_member(original_id)["status"], "retired")
        self.assertEqual(len(self.store.history(original_id, "project-a", goal_ref="goal-a")), 3)
        with self.assertRaises(LeaseConflict):
            self.store.assert_control(next_lease)

    def test_independent_processes_contend_for_exactly_one_control_lease(self):
        left = self.member("成员甲")
        right = self.member("成员乙")
        a_left = self.assignment(left)
        a_right = self.assignment(right)
        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(2)
        results = ctx.Queue()
        processes = [
            ctx.Process(target=_race_acquire, args=(str(self.db_path), a_left["assignment_id"], left["member_id"], barrier, results)),
            ctx.Process(target=_race_acquire, args=(str(self.db_path), a_right["assignment_id"], right["member_id"], barrier, results)),
        ]
        for process in processes:
            process.start()
        outcomes = [results.get(timeout=12), results.get(timeout=12)]
        for process in processes:
            process.join(timeout=12)
        self.assertEqual([p.exitcode for p in processes], [0, 0])
        self.assertEqual(sorted(outcomes), ["lost", "won"])
        self.assertIsNotNone(self.store.current_controller("project-a", "goal-a", "unit-a", now=101))

    def test_handoff_fences_old_runtime_and_late_result_keeps_original_attribution(self):
        original = self.member("原执行者")
        successor = self.member("接手者")
        old_assignment = self.assignment(original)
        new_assignment = self.assignment(successor)
        old = self.store.acquire_control(
            old_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=original["member_id"], runtime_id="runtime-old",
            model_id="model-old", now=10)
        new = self.store.handoff_control(
            old, new_assignment["assignment_id"], runtime_id="runtime-new", model_id="model-new",
            evidence=self.evidence("host://handoff/1"), now=11)
        self.assertEqual(new["fence"], old["fence"] + 1)
        self.assertEqual(self.store.current_controller("project-a", "goal-a", "unit-a", now=12)["member_id"], successor["member_id"])
        with self.assertRaises(LeaseConflict):
            self.store.assert_control(old, now=12)
        late_ref = "stage-e://goal-a/runtime/receipts/late-old"
        late_bytes = json.dumps({"invocationId": "late-old", "status": "succeeded"}).encode()
        late_evidence = self.evidence(late_ref, late_bytes)
        late = self.store.record_execution_result(
            old_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", fence=old["fence"], source_ref=late_ref,
            receipt_bytes=late_bytes, evidence=late_evidence,
            outcome="succeeded", occurred_at=12, now=13)
        self.assertTrue(late["late"])
        self.assertEqual(late["member_id"], original["member_id"])
        self.assertEqual(late["runtime_id"], "runtime-old")
        self.assertEqual(self.store.current_controller("project-a", "goal-a", "unit-a", now=13)["member_id"], successor["member_id"])
        duplicate = self.store.record_execution_result(
            old_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", fence=old["fence"], source_ref=late_ref,
            receipt_bytes=late_bytes, evidence=late_evidence,
            outcome="succeeded", occurred_at=12, now=14)
        self.assertEqual(duplicate["fact_id"], late["fact_id"])
        with self.assertRaises(MemberError):
            self.store.record_execution_result(
                old_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
                unit_ref="unit-a", fence=old["fence"], source_ref=late_ref,
                receipt_bytes=json.dumps({"invocationId": "late-old", "status": "failed"}).encode(),
                evidence=self.evidence(late_ref, json.dumps({"invocationId": "late-old", "status": "failed"}).encode()),
                outcome="failed", occurred_at=12, now=15)
        facts = self.store.task_facts("project-a", "goal-a", unit_ref="unit-a")
        self.assertEqual(len(facts), 3)
        self.assertEqual(len([f for f in facts if f["event_type"] == "receipt"]), 1)
        old_projection = self.store.project_facts(original["member_id"], "project-a", goal_ref="goal-a")
        new_projection = self.store.project_facts(successor["member_id"], "project-a", goal_ref="goal-a")
        self.assertEqual(old_projection["handoff"]["related_member_id"], successor["member_id"])
        self.assertEqual(new_projection["handoff"]["related_member_id"], original["member_id"])

    def test_project_and_model_scoping_and_experience_review_retraction_correction(self):
        author = self.member("经验作者")
        reviewer = self.member("独立审核者")
        a = self.assignment(author, project="project-a", goal="goal-a", unit="unit-a")
        b = self.assignment(author, project="project-b", goal="goal-b", unit="unit-b", authority="authority-b")
        fact_a = self.receipt_fact(a, "evidence-a", runtime_id="runtime-a-v1", model_id="model-v1")
        ref_a = fact_a["source_ref"]
        fact_a_v2 = self.receipt_fact(a, "evidence-a-v2", runtime_id="runtime-a-v2", model_id="model-v2")
        ref_a_v2 = fact_a_v2["source_ref"]
        fact_b = self.receipt_fact(b, "evidence-b", runtime_id="runtime-b", model_id="model-v1")
        candidate = self.store.propose_experience(
            author["member_id"], "project-a", method="先验证输入再执行",
            applies_to=["validation"], conditions="结构化输入", counterexamples="", outcome="useful",
            evidence=fact_a["evidence"], model_scope="model-v1", confidence_bps=6000)
        self.assertEqual(candidate["status"], "candidate")
        with self.assertRaises(MemberError):
            self.store.propose_experience(
                author["member_id"], "project-a", method="伪造能力",
                applies_to=["validation"], conditions="", counterexamples="", outcome="useful",
                evidence=self.evidence("stage-e://goal-a/not-a-real-fact"))
        with self.assertRaises(MemberError):
            self.store.propose_experience(
                author["member_id"], "project-a", method="伪称跨模型",
                applies_to=["validation"], conditions="", counterexamples="", outcome="useful",
                evidence=fact_a["evidence"], model_scope="model-agnostic")
        with self.assertRaises(MemberError):
            self.store.propose_experience(
                author["member_id"], "project-a", method="错误模型归属",
                applies_to=["validation"], conditions="", counterexamples="", outcome="useful",
                evidence=fact_a["evidence"], model_scope="model-v2")
        with self.assertRaises(MemberError):
            self.store.review_experience(candidate["experience_id"], author["member_id"],
                                         decision="confirm", review_fact_id="fact_missing")
        foreign_assignment = self.assignment(
            reviewer, project="project-b", goal="goal-b", unit="unit-b",
            scope=("read", "review"))
        foreign_review = self.store.record_review(
            foreign_assignment["assignment_id"], project_id="project-b", goal_ref="goal-b",
            unit_ref="unit-b", candidate_ref="artifact://goal-b/other-project",
            candidate_sha256=hashlib.sha256(b"other-project").hexdigest(), verdict="accepted",
            source_ref="independent-review://goal-b/other-project",
            evidence=self.evidence("independent-review://goal-b/other-project"))
        with self.assertRaises(MemberError):
            self.store.review_experience(candidate["experience_id"], reviewer["member_id"],
                                         decision="confirm", review_fact_id=foreign_review["fact_id"])
        review_assignment = self.assignment(reviewer, scope=("read", "review"))
        target = self.store.experience_review_target(candidate["experience_id"])
        bad_review = self.store.record_review(
            review_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", candidate_ref=target["candidate_ref"],
            candidate_sha256="0" * 64, verdict="accepted",
            source_ref="independent-review://goal-a/wrong-experience-digest",
            evidence=self.evidence("independent-review://goal-a/wrong-experience-digest"))
        with self.assertRaises(MemberError):
            self.store.review_experience(candidate["experience_id"], reviewer["member_id"],
                                         decision="confirm", review_fact_id=bad_review["fact_id"])
        review_fact = self.store.record_review(
            review_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", candidate_ref=target["candidate_ref"],
            candidate_sha256=target["candidate_sha256"], verdict="accepted",
            source_ref="independent-review://goal-a/experience-candidate",
            evidence=self.evidence("independent-review://goal-a/experience-candidate"))
        confirmed = self.store.review_experience(
            candidate["experience_id"], reviewer["member_id"], decision="confirm",
            review_fact_id=review_fact["fact_id"], confidence_bps=7500)
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(self.store.list_experiences(author["member_id"], "project-a", model_id="model-v1")[0]["experience_id"], candidate["experience_id"])
        self.assertEqual(self.store.list_experiences(author["member_id"], "project-a", model_id="model-v2"), [])
        self.assertEqual(self.store.list_experiences(author["member_id"], "project-b"), [])
        self.assertEqual(self.store.get_fact(fact_b["fact_id"])["project_id"], "project-b")
        self.assertEqual(self.store.capability_query("project-a", "validation"), [])

        replacement = self.store.correct_experience(
            candidate["experience_id"], method="改为先验证并对失败输入停止",
            applies_to=["validation"], conditions="格式已验证", counterexamples="无效输入",
            outcome="mixed", evidence=fact_a["evidence"], model_scope="model-v1")
        replacement_target = self.store.experience_review_target(replacement["experience_id"])
        corrected_review = self.store.record_review(
            review_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a", unit_ref="unit-a",
            candidate_ref=replacement_target["candidate_ref"],
            candidate_sha256=replacement_target["candidate_sha256"], verdict="accepted",
            source_ref="independent-review://goal-a/correction", evidence=self.evidence("independent-review://goal-a/correction"))
        final = self.store.review_experience(
            replacement["experience_id"], reviewer["member_id"], decision="confirm",
            review_fact_id=corrected_review["fact_id"], confidence_bps=8500)
        self.assertEqual(final["status"], "confirmed")
        self.assertEqual(self.store.get_experience(candidate["experience_id"])["status"], "corrected")
        self.assertEqual(self.store.capability_query("project-a", "validation", model_id="model-v1")[0]["experience_id"], replacement["experience_id"])

        cross_model = self.store.propose_experience(
            author["member_id"], "project-a", method="两模型均验证的经验",
            applies_to=["cross-model"], conditions="两个模型证据", counterexamples="",
            outcome="useful", evidence=[*fact_a["evidence"], *fact_a_v2["evidence"]],
            model_scope="model-agnostic")
        cross_target = self.store.experience_review_target(cross_model["experience_id"])
        cross_review = self.store.record_review(
            review_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a", unit_ref="unit-a",
            candidate_ref=cross_target["candidate_ref"], candidate_sha256=cross_target["candidate_sha256"],
            verdict="accepted", source_ref="independent-review://goal-a/cross-model",
            evidence=self.evidence("independent-review://goal-a/cross-model"))
        self.store.review_experience(cross_model["experience_id"], reviewer["member_id"],
                                     decision="confirm", review_fact_id=cross_review["fact_id"])
        self.assertEqual(self.store.capability_query("project-a", "cross-model")[0]["experience_id"], cross_model["experience_id"])
        self.assertEqual(self.store.capability_query("project-a", "cross-model", model_id="model-v2")[0]["experience_id"], cross_model["experience_id"])

        retract_candidate = self.store.propose_experience(
            author["member_id"], "project-a", method="待撤回的错误经验",
            applies_to=["validation"], conditions="", counterexamples="", outcome="useful",
            evidence=fact_a["evidence"], model_scope="model-v1")
        retract_target = self.store.experience_review_target(retract_candidate["experience_id"])
        retraction_fact = self.store.record_review(
            review_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a", unit_ref="unit-a",
            candidate_ref=retract_target["candidate_ref"],
            candidate_sha256=retract_target["candidate_sha256"], verdict="accepted",
            source_ref="independent-review://goal-a/retraction", evidence=self.evidence("independent-review://goal-a/retraction"))
        retracted = self.store.retract_experience(
            retract_candidate["experience_id"], reviewer["member_id"], review_fact_id=retraction_fact["fact_id"],
            reason_ref="review-reason-1")
        self.assertEqual(retracted["status"], "retracted")

    def test_temporary_member_reclamation_scrubs_ephemeral_profile_but_keeps_accountability(self):
        temp = self.member("短期子蜂群", kind="temporary", cohort_id="cohort-1",
                           profile={"ephemeral_context": "discard after work"})
        assignment = self.assignment(temp)
        receipt = self.receipt_fact(assignment, "temp-1", runtime_id="sensitive-runtime", model_id="model-old")
        self.store.acquire_control(
            assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", member_id=temp["member_id"], runtime_id="sensitive-runtime-2",
            model_id="model-old")
        reclaimed = self.store.reclaim_temporary(temp["member_id"])
        self.assertEqual(reclaimed["status"], "reclaimed")
        self.assertEqual(reclaimed["display_name"], "[reclaimed]")
        self.assertEqual(reclaimed["profile"], {})
        facts = self.store.history(temp["member_id"], "project-a")
        self.assertEqual(len(facts), 2)
        receipt_fact = next(f for f in facts if f["event_type"] == "receipt")
        self.assertEqual(receipt_fact["fact_id"], receipt["fact_id"])
        self.assertEqual(receipt_fact["source_ref"], "stage-e://goal-a/runtime/receipts/temp-1")
        self.assertEqual(receipt_fact["runtime_id"], None)
        self.assertEqual(receipt_fact["model_id"], "model-old")
        self.assertEqual(receipt_fact["details"], {})
        self.assertEqual(self.store.get_assignment(assignment["assignment_id"])["status"], "ended")
        self.assertEqual(self.store.get_assignment(assignment["assignment_id"])["scope"], [])
        self.assertIsNone(self.store.current_controller("project-a", "goal-a", "unit-a"))
        db = self.store._connect()
        try:
            lease_row = db.execute("SELECT runtime_id,model_id,token_hash,state FROM leases WHERE assignment_id=?",
                                   (assignment["assignment_id"],)).fetchone()
            history_row = db.execute("SELECT runtime_id,model_id FROM lease_history WHERE assignment_id=?",
                                     (assignment["assignment_id"],)).fetchone()
        finally:
            db.close()
        self.assertEqual(tuple(lease_row), ("[reclaimed]", "[reclaimed]", None, "revoked"))
        self.assertEqual(tuple(history_row), ("[reclaimed]", "[reclaimed]"))
        with self.assertRaises(MemberError):
            self.store.propose_experience(
                temp["member_id"], "project-a", method="durable ability", applies_to=["x"],
                conditions="", counterexamples="", outcome="useful",
                evidence=self.evidence("stage-e://goal-a/runtime/receipts/temp-1"))

    def test_reviewer_author_relationship_is_queryable_for_independent_audit(self):
        author = self.member("施工者")
        reviewer = self.member("审查者")
        author_assignment = self.assignment(author)
        review_assignment = self.assignment(reviewer, scope=("read", "review"))
        artifact = "artifact://goal-a/release"
        self.fact(author_assignment, "contribution", "artifact", details={"artifact_ref": artifact})
        self.store.record_review(
            review_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a", unit_ref="unit-a",
            candidate_ref=artifact, candidate_sha256=hashlib.sha256(b"release").hexdigest(), verdict="accepted",
            source_ref="independent-review://goal-a/artifact", evidence=self.evidence("independent-review://goal-a/artifact"))
        result = self.store.review_relationships("project-a", "goal-a", candidate_ref=artifact)
        self.assertEqual(result["reviews"][0]["author_member_ids"], [author["member_id"]])
        self.assertFalse(result["reviews"][0]["conflicts"])
        self.assertEqual(self.store.review_relationships("project-b", "goal-b")["reviews"], [])
