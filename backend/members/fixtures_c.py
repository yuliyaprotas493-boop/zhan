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


def _race_acquire(db_path: str, assignment_id: str, member_id: str,
                  barrier, results) -> None:
    store = MemberStore(db_path)
    barrier.wait(timeout=8)
    try:
        store.acquire_control(assignment_id, project_id="project-a", goal_ref="goal-a",
                              unit_ref="unit-a", member_id=member_id,
                              runtime_id="runtime-race", model_id="model-race",
                              ttl_seconds=30, now=100)
        results.put("won")
    except LeaseConflict:
        results.put("lost")


def _read_store_state(db_path: str, member_id: str, project_id: str, results) -> None:
    store = MemberStore(db_path)
    results.put((store.get_member(member_id)["member_id"],
                 [fact["fact_id"] for fact in store.history(member_id, project_id)]))


class MemberFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="zhan-batch2-c-")
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "member-registry.sqlite3"
        self.store = MemberStore(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def evidence(ref: str, payload: bytes | str = b"receipt") -> list[dict]:
        if isinstance(payload, str):
            payload = payload.encode()
        return [{"kind": "task_receipt", "ref": ref,
                 "sha256": hashlib.sha256(payload).hexdigest()}]

    def member(self, name: str, *, kind="formal", cohort_id=None, profile=None) -> dict:
        member = self.store.create_member(name, "研发成员", kind=kind,
                                          cohort_id=cohort_id, profile=profile or {})
        self.store.activate_member(member["member_id"])
        return member

    def assignment(self, member: dict, *, project="project-a", goal="goal-a",
                   unit="unit-a", authority="authority-a", scope=("read", "execute"), now=None) -> dict:
        return self.store.assign_task(member["member_id"], project, goal,
                                      unit_ref=unit, authority_ref=authority, scope=scope, now=now)

    def fact(self, assignment: dict, event: str, suffix: str, *,
             source_system="stage-e", outcome="succeeded", details=None,
             goal="goal-a", project="project-a", unit="unit-a", occurred_at=10) -> dict:
        ref = f"stage-e://{goal}/runtime/receipts/{suffix}"
        return self.store.record_task_fact(
            assignment["assignment_id"], project_id=project, goal_ref=goal,
            unit_ref=unit, event_type=event, source_system=source_system,
            source_ref=ref, evidence=self.evidence(ref), outcome=outcome,
            runtime_id="runtime-old", model_id="model-old", occurred_at=occurred_at,
            details=details or {})

    def receipt_fact(self, assignment: dict, invocation: str, *, runtime_id: str,
                     model_id: str, outcome="succeeded") -> dict:
        project_id = assignment["project_id"]
        goal_ref = assignment["goal_ref"]
        unit_ref = assignment["unit_ref"]
        source_ref = f"stage-e://{goal_ref}/runtime/receipts/{invocation}"
        receipt_bytes = json.dumps({"invocationId": invocation, "status": outcome}).encode()
        lease = self.store.acquire_control(
            assignment["assignment_id"], project_id=project_id, goal_ref=goal_ref,
            unit_ref=unit_ref, member_id=assignment["member_id"],
            runtime_id=runtime_id, model_id=model_id)
        return self.store.record_execution_receipt(
            assignment["assignment_id"], lease, source_system="stage-e", source_ref=source_ref,
            receipt_bytes=receipt_bytes, evidence=self.evidence(source_ref, receipt_bytes),
            outcome=outcome)

    def reviewer_fact(self, reviewer_assignment: dict, *, candidate_ref: str,
                      candidate_sha256: str) -> dict:
        return self.store.record_review(
            reviewer_assignment["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", candidate_ref=candidate_ref,
            candidate_sha256=candidate_sha256, verdict="accepted",
            source_ref="independent-review://goal-a/review-1",
            evidence=self.evidence("independent-review://goal-a/review-1"))
