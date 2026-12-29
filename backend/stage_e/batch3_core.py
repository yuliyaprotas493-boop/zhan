"""Private, opt-in Workbench adapter. Authority, records and review remain host-owned."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from shutil import copyfile

from batch2_protocol import Refusal, digest
from stage_g.dispatch import Lease, Ports, Verdict, dispatch, manifest, valid_until
from . import execution, admission_refusal
from .planner import AUTHORITY
from genorg.org_base import DEFAULT_LIMITS
from .batch2_dispatch import call
from .batch2_local import LocalUnit, STEP


@dataclass(frozen=True)
class _Bound(Ports):
    core: object = None

    @property
    def core_scope(self):
        return self.core.scope.copy()


class Core(LocalUnit):
    """One shared assembly per isolated host. No scheduler, new ledger or model route."""

    def __init__(self, root, *, org_id, project_id, appoint, current, contract_for,
                 review_for, cancelled, parallelism=2, retain=None, release_temp=None, **deps):
        if type(self)._contract is Core._contract and not callable(contract_for):
            raise ValueError("host contract required")
        if not all(callable(f) for f in (appoint, current, review_for, cancelled)):
            raise ValueError("host authority required")
        if type(parallelism) is not int or not 1 <= parallelism <= min(
                DEFAULT_LIMITS["maxStationsPerGoal"], AUTHORITY["memoryBudgetMb"] // 160):
            raise ValueError("invalid worker bound")
        if not all(isinstance(value, str) and value.strip() for value in (org_id, project_id)):
            raise ValueError("host scope required")
        self.scope = dict(org_id=org_id, project_id=project_id)
        self.retain, self.release_temp = retain, release_temp
        self.contract_for, self.review_for = contract_for, review_for
        self.active = ContextVar("worker")
        self.host_policy = deps.pop("policy")
        super().__init__(root, policy=self.scoped_policy, **deps)
        # BudgetLedger retains one connection per calling thread until close.
        # Reuse only within this isolated host, including settlement lookups.
        self.pool = ThreadPoolExecutor(max_workers=parallelism, thread_name_prefix="core")
        # The outer handle identifies the appointment only. A alone reserves and settles B.
        self.delegation = _Bound(appoint, self.bind, current, self.accounted, self.review,
                                 self.execute, cancelled, parallelism, core=self)

    def close(self):
        """Host stops submissions and drains Workbench commands before closing."""
        self.pool.shutdown(wait=True)
        self.ports["B"].target.ledger.close()

    def key(self, t):
        return dict(org_id=self.scope["org_id"], project_id=self.scope["project_id"],
                    goal_id=t.goal_id, revision=t.revision, unit_id=t.unit_id,
                    attempt_id=t.attempt_id, invocation_id=t.invocation_id)

    def scoped_policy(self, key, binding):
        """Check C against the host grant before F can read a single source body."""
        lease, guard, _ = self.active.get()
        a = lease.appointment
        t = a.ticket
        if (key != self.key(t) or binding["member_id"] != a.member_id
                or binding["assignment_ref"] != a.appointment_id or guard(lease) is not True
                or self.delegation.cancelled(t) is not False):
            return None
        grant = self.host_policy(key.copy(), binding.copy())
        if not grant:
            return None
        db = self.ports["C"].target.registry(key["org_id"])
        current = db.current_controller(key["project_id"], t.goal_id, t.unit_id)
        if (not current or current["member_id"] != a.member_id
                or current["assignment_id"] != self.resolve(a.appointment_id)["assignment_id"]
                or type(grant["epoch"]) is not int or grant["epoch"] != current["fence"]
                or any(grant[field] != current[field] for field in ("runtime_id", "model_id"))):
            return None
        if t.group:
            lead = db.get_member(a.group_lead)
            member = db.get_member(a.member_id)
            if (lead["kind"] != "formal" or lead["status"] != "active"
                    or member["kind"] == "temporary" and member["parent_member_id"] != a.group_lead):
                return None
        return grant

    def release_worker(self, lease):
        """Only reclaim an explicitly dedicated one-invocation member after settlement."""
        a = lease.appointment
        key = self.key(a.ticket)
        db = self.ports["C"].target.registry(key["org_id"])
        member = db.get_member(a.member_id)
        if (member["kind"] == "temporary" and member["cohort_id"] == key["invocation_id"]
                and self.release_temp(key.copy(), a.member_id) is True):
            return db.reclaim_temporary(a.member_id)["status"]
        return "retained"

    capabilities = ("fn.fs.write",)

    def bind(self, a):
        t = a.ticket
        if t.capability not in self.capabilities or len(t.outputs) != 1:
            raise ValueError("unsupported delegated effect")
        return Lease(a, digest([self.key(t), a.appointment_id]), a.expires_at)

    def accounted(self, lease, summary):
        key = self.key(lease.appointment.ticket)
        row = self.pool.submit(call, self.ports, key, "B", "lookup").result()
        if "refusalReceipt" in summary:
            cap = lease.appointment.ticket.capability
            admission_refusal.verify(self,key,cap,summary["refusalReceipt"])
            return (all(summary.get(k)==v for k,v in admission_refusal.outcome(key,cap).items())
                    and not any(summary.get(k) for k in ("startConfirmed", "retryable", "artifacts"))
                    and row["state"]=="settled" and row["usage"]==admission_refusal.NO_STEP)
        if summary["status"] in ("not_sent", "denied", "cancelled"):
            return row["state"] in ("absent", "released")
        return (summary["status"] in ("succeeded", "failed") and row["state"] == "settled"
                and row["usage"] == STEP)

    def _output(self, key):
        lease, guard, _ = self.active.get()
        t = lease.appointment.ticket
        if key != self.key(t):
            raise Refusal("WRONG_TICKET")
        return t.outputs[0]

    def admit(self, key, data):
        lease, guard, _ = self.active.get()
        return (super().admit(key, data) and guard(lease) is True
                and self.delegation.cancelled(lease.appointment.ticket) is False
                and valid_until(lease.expires_at))

    def worker(self, lease, run, goal, guard, *, attempt=1):
        evidence = {"attempt": attempt}
        token = self.active.set((lease, guard, evidence))
        try:
            summary, files = dispatch(self.delegation, lease, run, goal, guard)
            if "refusalReceipt" in evidence and summary.get("reason") == admission_refusal.CODE:
                summary["refusalReceipt"] = evidence["refusalReceipt"]
            if "rejected" in evidence and summary["status"] == "succeeded":
                # The private tool ran and was charged. No rejected byte may be published.
                summary.update(status="failed", runtimeStatus="succeeded", startConfirmed=True,
                               reason="CHECK_FAILED", artifacts=[], retryable=evidence["rejected"])
                files = {}
            denial = evidence.pop("unsent", None)
            if denial and summary["status"] == "unknown":
                summary = dict(status="denied", reason=denial)
            return summary, files, evidence
        finally:
            self.active.reset(token)

    def _contract(self, t, run, path, key):
        ref = self.contract_for(t)
        contract = self.resolve(ref)
        text = run["input"]["content"]
        if (run != dict(capabilityId="fn.fs.write", input=dict(path=path, content=text), outputs=[path])
                or contract["plan_digest"] != t.plan_digest or contract["run_digest"] != t.run_digest
                or contract["key"] != key or contract["review_required"] is not True
                or contract["expected_sha256"] != sha256(text.encode()).hexdigest()):
            raise Refusal("UNBOUND_WORK")
        return ref

    def execute(self, lease, run, candidate, runtime):
        a = lease.appointment
        t = a.ticket
        key = self.key(t)
        path = self._output(key)
        try:
            ref = self._contract(t, run, path, key)
            result = self.run(key, ref, a.appointment_id, a.member_id,
                              expected_epoch=self.active.get()[2]["attempt"] - 1)
        except Refusal as exc:
            # Stage G has entered receive but A may still be before mark_sending.
            # Only downgrade explicit refusals with matching unsent budget state.
            if str(exc) in ("BUDGET_EXHAUSTED", "STALE_AUTHORITY", "NOT_AUTHORIZED",
                            "UNSUPPORTED_CONTRACT", "ASSIGNMENT_INVALID", "INVALID_PROJECT_INPUT",
                            "UNAUTHORIZED_PLAN", "REWORK_DENIED", "MISSING_REQUIRED", "SOURCE_INVALID"):
                if call(self.ports, key, "B", "lookup")["state"] in ("absent", "released"):
                    self.active.get()[2]["unsent"] = str(exc)
            raise
        if result.get("refused"):
            self.active.get()[2]["refusalReceipt"] = result["receipt_ref"]
            return admission_refusal.outcome(key,t.capability)
        raw = execution.read_receipt(t.invocation_id, self.folder(key) / "runtime")
        if result["state"] == "succeeded":
            if result["verdict"]["machine"] != "pass":
                self.active.get()[2]["rejected"] = self._retry(key, result)
            src = self.folder(key) / "candidate"
            raw["_artifacts"], _ = manifest(src, t.outputs)
            dest = candidate / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            copyfile(src / path, dest)
            self.active.get()[2]["bundle"] = result["bundle"]
        return raw

    def _retry(self, key, result):
        return False

    def evaluate(self, key, bundle, **kwargs):
        # A sibling may finish between C.history and D. Refresh only the unsigned
        # machine check. Never carry a review over to a different history.
        if kwargs or self.active.get(None) is None:
            return super().evaluate(key, bundle, **kwargs)
        for _ in range(self.delegation.parallelism):
            try:
                return super().evaluate(key, bundle)
            except Refusal as exc:
                if str(exc) != "HISTORY_CHANGED":
                    raise
                bundle["history_ref"] = call(self.ports, key, "C", "history")["history_ref"]
        return super().evaluate(key, bundle)

    def check_raw_receipt(self, key, bundle):
        record = self.resolve(bundle["candidate_ref"])
        proof = self.resolve(record["receipt_ref"])
        if (proof["key"] != key or proof["raw"]["invocation_id"] != key["invocation_id"]
                or sha256(self.raw(key)).hexdigest() != proof["raw"]["receipt_sha256"]):
            raise Refusal("EVIDENCE_CHANGED")

    def review(self, lease, artifact_digest, artifacts, *, bundle, evidence):
        """Refresh full participation before looking up a signature, including siblings."""
        t = lease.appointment.ticket
        key = self.key(t)
        self.check_raw_receipt(key, bundle)
        contract = self.resolve(bundle["contract_ref"])
        if (contract["key"] != key or contract["plan_digest"] != t.plan_digest
                or contract["run_digest"] != t.run_digest or contract["outputs"] != list(t.outputs)
                or contract["review_required"] is not True
                or {a["path"]: a["sha256"] for a in artifacts} != self.resolve(bundle["manifest_ref"])):
            raise Refusal("EVIDENCE_CHANGED")
        history = call(self.ports, key, "C", "history")
        updated = dict(bundle, history_ref=history["history_ref"])
        ref = self.review_for(key.copy(), updated.copy())
        result = self.evaluate(key, updated, review_ref=ref)
        if result["machine"] != "pass" or result["review"] == "fail":
            raise Refusal("REVIEW_FAILED")
        if not ref or result["review"] != "pass" or result["deliverable"] is not True:
            return None
        reviewer = self.resolve(ref)["reviewer"]["member"]
        if reviewer == lease.appointment.group_lead:
            raise Refusal("REVIEWER_LED_TEAM")
        evidence.update(review_ref=ref, history_ref=updated["history_ref"])
        return Verdict(t.invocation_id, artifact_digest, reviewer, True)

    def _method(self, ticket, rec):
        return dict(applies_to=[ticket.capability],
                    method="用已授权的单一文本生成隔离副本，双读清单并核对约定摘要后交付。",
                    conditions="仅适用于指定路径与预期内容摘要的本地文本写入。",
                    counterexamples="来源撤回、跨项目或摘要不符时禁止复用。")

    def learn(self, lease, rec, *, retain=None):
        """Only the existing member store retains evidence-backed, unconfirmed methods."""
        a = lease.appointment
        t = a.ticket
        key = self.key(t)
        if (retain or self.retain)(key.copy(), a.member_id, rec["verification"].copy()) is not True:
            return "not_authorized"
        db = self.ports["C"].target.registry(key["org_id"])
        if db.get_member(a.member_id)["kind"] != "formal":
            return "temporary"
        source = f"stage-e://{t.goal_id}/runtime/receipts/{t.invocation_id}"
        facts = db.task_facts(key["project_id"], t.goal_id)
        fact, = (f for f in facts if f["event_type"] == "receipt" and f["member_id"] == a.member_id
                 and f["unit_ref"] == t.unit_id and f["source_ref"] == source and f["outcome"] == "succeeded")
        evidence = [dict(kind="task_receipt", ref=source, sha256=sha256(self.raw(key)).hexdigest())]
        if fact["evidence"] != evidence or fact["late"]:
            raise Refusal("EVIDENCE_CHANGED")
        row = db.propose_experience(a.member_id, key["project_id"], **self._method(t, rec),
            evidence=evidence, outcome="useful", model_scope=fact["model_id"], once_per_receipt=retain is not None)
        return row["experience_id"]
