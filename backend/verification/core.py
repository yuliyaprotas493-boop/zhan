"""Batch2-D 意图保真与交付验证：纯判定层，复用既有回执/产物哈希，不另建任务系统。

四级状态分开表达：machine_checked / independently_reviewed / deliverable / user_signed。
不信任自称：claimed_complete、claimed_identity、claimed_test_pass 一律不作证据；
证据必须绑定条款、候选摘要与原始工具回执引用。替身审查须标 substitute=True，
不能冒充真实跨家族独审（require_cross_family 时替身不满足）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@dataclass
class GoalVersion:
    version: int
    clauses: dict  # id -> {"text":str,"constraints":[str]}
    parent: int | None = None
    changed: tuple = ()  # 本版相对父版变更/删除的条款 id

    @property
    def clause_hashes(self) -> dict:
        return {k: _h(v) for k, v in self.clauses.items()}

    @property
    def digest(self) -> str:
        return _h({"v": self.version, "c": self.clause_hashes})

    def revise(self, changes: dict, removed: tuple = ()) -> "GoalVersion":
        clauses = {k: dict(v) for k, v in self.clauses.items()}
        for k in removed:
            clauses.pop(k, None)
        clauses.update(changes)
        changed = tuple(sorted(set(changes) | set(removed)))
        return GoalVersion(self.version + 1, clauses, parent=self.version, changed=changed)


@dataclass
class Candidate:
    cid: str
    goal_version: int
    artifacts: dict = field(default_factory=dict)   # name -> sha256（实际产物）
    deleted: tuple = ()
    claimed_complete: bool = False                  # 自称，不作证据
    workers: tuple = ()  # ({"member","instance","family"}) 实际参与者（含历史，防换名）

    @property
    def digest(self) -> str:
        return _h({"a": self.artifacts, "d": sorted(self.deleted)})


@dataclass
class Evidence:
    clause_id: str
    kind: str            # test | receipt | artifact
    ref: str             # 原始工具回执/产物引用
    candidate_digest: str
    passed: bool
    source: str = "tool"  # tool 才算；self_claim 不算


@dataclass
class Review:
    reviewer: dict       # {"member","instance","family"}
    goal_version: int
    candidate_digest: str
    covered: tuple       # 实际审过的条款
    clause_hashes: dict  # 审时各条款哈希（修订后判受影响范围）
    verdict: str = "pass"
    reviewed_deleted: tuple = ()
    substitute: bool = False  # 本地替身，必须明标


def independence(workers: tuple, reviewer: dict) -> dict:
    return {
        "member_independent": all(w.get("member") != reviewer.get("member") for w in workers),
        "instance_independent": all(w.get("instance") != reviewer.get("instance") for w in workers),
        "family_independent": all(w.get("family") != reviewer.get("family") for w in workers),
    }


def evaluate(goal: GoalVersion, cand: Candidate, evidence: list, review: Review | None,
             *, require_cross_family: bool = True, max_clauses_per_review: int = 50,
             rework_attempts: int = 0, max_rework: int = 3, user_signed: bool = False) -> dict:
    failures, pending = [], []

    def fail(clause, reason, need):
        failures.append({"clause": clause, "reason": reason, "need": need})

    # 机器检查：每条款须有绑定当前候选摘要的工具证据且通过；无产物直接失败
    machine_ok = True
    if cand.goal_version != goal.version:
        machine_ok = False
        fail(None, "candidate_goal_version_mismatch", "候选须绑定当前目标版本，重新提交")
    if not goal.clauses:
        machine_ok = False
        fail(None, "empty_goal", "目标条款为空不能交付")
    if not cand.artifacts or any(not isinstance(v, str) or not v.strip() for v in cand.artifacts.values()):
        machine_ok = False
        fail(None, "no_artifacts", "提交实际产物及其哈希，自称完成无效")
    for cid in goal.clauses:
        ev = [e for e in evidence if e.clause_id == cid and e.source == "tool"
              and e.candidate_digest == cand.digest and isinstance(e.ref, str) and e.ref.strip()
              and isinstance(e.kind, str) and e.kind.strip()]
        if not ev:
            machine_ok = False
            fail(cid, "missing_evidence", "补绑定当前候选的测试/回执证据")
        elif not all(e.passed is True for e in ev):
            machine_ok = False
            fail(cid, "evidence_failed", "修复后重跑并补通过的工具回执")

    # 独立审查
    reviewed_ok = False
    if not cand.workers or any(not isinstance(w, dict) or any(
            not isinstance(w.get(k), str) or not w[k].strip()
            for k in ("member", "instance", "family")) for w in cand.workers):
        fail(None, "worker_identity_empty", "施工履历不完整")
    indep = independence(tuple(w for w in cand.workers if isinstance(w, dict)), review.reviewer) if review else None
    if review is None:
        pending.append("awaiting_independent_review")
    else:
        if not all(isinstance(review.reviewer.get(k), str) and review.reviewer[k].strip()
                   for k in ("member", "instance", "family")):
            fail(None, "reviewer_identity_empty", "审核人成员/实例/家族须完整非空")
        if review.goal_version != goal.version:
            fail(None, "review_goal_version_mismatch", "审查须绑定当前目标版本")
        if len(goal.clauses) > max_clauses_per_review:
            pending.append("candidate_exceeds_review_capacity:split_required")
        if not indep["member_independent"] or not indep["instance_independent"]:
            fail(None, "reviewer_participated", "换未参与施工的成员与实例独审")
        if require_cross_family and (not indep["family_independent"] or review.substitute):
            pending.append("awaiting_cross_family_review" if not review.substitute
                           else "substitute_review_not_cross_family")
        # 条款级有效性：修订只失效受影响条款；候选变化使绑定摘要失效
        stale = []
        for cid in goal.clauses:
            if cid not in review.covered:
                stale.append(cid)
            elif review.clause_hashes.get(cid) != goal.clause_hashes[cid]:
                stale.append(cid)
        if review.candidate_digest != cand.digest:
            stale = sorted(set(stale) | set(goal.clauses))
            fail(None, "candidate_changed_after_review", "对当前候选摘要重新审查")
        if stale and review.candidate_digest == cand.digest:
            fail(None, "review_coverage_incomplete:" + ",".join(sorted(stale)),
                 "补审未覆盖/已修订条款，未受影响条款结论保留")
        if set(cand.deleted) - set(review.reviewed_deleted):
            fail(None, "deletions_not_reviewed", "审查须覆盖删除清单")
        if review.verdict != "pass":
            fail(None, "review_rejected", "按审查意见返工后重审")
        reviewed_ok = (not failures and not pending and review.verdict == "pass"
                       and indep["member_independent"] and indep["instance_independent"]
                       and (indep["family_independent"] and not review.substitute
                            if require_cross_family else True))

    if rework_attempts > max_rework:
        pending.append("rework_bound_exceeded:escalate_to_user")

    deliverable = bool(machine_ok and reviewed_ok and not pending)
    return {
        "machine_checked": machine_ok,
        "independently_reviewed": reviewed_ok,
        "deliverable": deliverable,
        "user_signed": bool(user_signed and deliverable),
        "independence": indep,
        "failures": failures,
        "pending": pending,
        "goal_digest": goal.digest,
        "candidate_digest": cand.digest,
    }


class DeliveryLedger:
    """重复验收不重复交付：同目标版+候选摘要只交付一次。"""
    def __init__(self):
        self._done = set()

    def deliver(self, verdict: dict) -> dict:
        if not verdict.get("deliverable"):
            return {"delivered": False, "reason": "not_deliverable"}
        key = (verdict["goal_digest"], verdict["candidate_digest"])
        if key in self._done:
            return {"delivered": False, "reason": "already_delivered", "duplicate": True}
        self._done.add(key)
        return {"delivered": True, "key": key}
