"""In-process integration surface for offline, immutable project orders."""
from contextvars import ContextVar
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from time import monotonic_ns

from batch2_protocol import Refusal, digest, scope
from stage_g.dispatch import run_digest, valid_until
from . import execution
from .batch3_core import Core
from .project_learning import ProjectLearning
from .batch2_local import STEP
from .orchestrator import Workbench
from .request_identity import command
from .project_jobs import CAPS, jobs, prepare_input, proposal, run_for


class ProjectHost(ProjectLearning, Core):
    """One host per authorized project. No network, source writes or signature generation."""
    capabilities = tuple(sorted(set(CAPS.values())))
    batch_review = True

    def __init__(self, root, *, project, authorize_plan, authorize_rework=None, reuse=None,
                 plan_for_text=None, **deps):
        self.project = Path(project).resolve(strict=True)
        root = Path(root).resolve()
        if (not self.project.is_dir() or root.is_relative_to(self.project)
                or self.project.is_relative_to(root) or not callable(authorize_plan)):
            raise ValueError("require disjoint private and project directories and trusted authority")
        self.plan_for_text = plan_for_text
        self.authorize_plan = authorize_plan
        self.authorize_rework, self.reuse = authorize_rework, reuse
        self.prepared = ContextVar("project_input")
        super().__init__(root / "private", contract_for=None, **deps)
        self.delegation = replace(self.delegation, rework=int(callable(authorize_rework)))
        self.scope["project_root_digest"] = digest(str(self.project))
        self.workbench = Workbench(root / "goals", delegation=self.delegation)
        self.workbench.project_host = self

    def plan(self, ref):
        if (not isinstance(ref, str) or not ref or "__GOALID__" in ref
                or self.authorize_plan(self.scope.copy(), ref) is not True):
            raise Refusal("UNAUTHORIZED_PLAN")
        plan = self.resolve(ref)
        if (plan["org_id"] != self.scope["org_id"] or plan["project_id"] != self.scope["project_id"]
                or type(plan["policy_version"]) is not int or plan["policy_version"] < 1):
            raise Refusal("WRONG_PROJECT")
        return plan

    def submit(self, plan_ref, *, request_id):
        return self._submit_plan(plan_ref, self.plan(plan_ref), request_id)

    def submit_text(self, text, *, request_id):
        """Only a trusted local lookup may translate V9 text to an existing order."""
        if not callable(self.plan_for_text) or not isinstance(text, str) or not text.strip():
            raise Refusal("NO_APPROVED_ORDER")
        ref = self.plan_for_text(self.scope.copy(), text)
        plan = self.plan(ref)
        if plan["objective"] != text:
            raise Refusal("INTENT_MISMATCH")
        return self._submit_plan(ref, plan, request_id)

    def _submit_plan(self, plan_ref, plan, request_id, *, original=None):
        if not request_id:
            raise ValueError("request_id required")
        draft = proposal(plan_ref, plan)
        files = len(draft["units"]) - int(draft["units"][-1]["id"] == "index")
        lanes = plan.get("lanes", 31)
        if files > lanes > self.delegation.parallelism:
            raise Refusal("REUSED_LANES_EXCEED_CAPACITY")
        return self.workbench.submit(original or plan["objective"], draft, request_id=request_id)

    def _check_goal(self, goal_id):
        meta = self.workbench.meta(goal_id)
        if meta.get("delegation", {}).get("coreScope") != self.scope:
            raise Refusal("WRONG_PROJECT")
        first = meta["proposal"]["units"][0]["run"]["input"]
        plan = self.plan(first["plan_ref"])
        if digest(plan) != first["plan_hash"]:
            raise Refusal("STALE_PLAN")

    def view(self, goal_id):
        self._check_goal(goal_id)
        return self.workbench.view(goal_id)

    def handoff(self, goal_id):
        from .handoff import cold_handoff
        with command(self.workbench, goal_id):
            self._check_goal(goal_id)
            return cold_handoff(self.workbench, goal_id)

    def control(self, goal_id, action):
        from . import control
        with command(self.workbench, goal_id):
            self._check_goal(goal_id)
            meta = self.workbench.meta(goal_id)
            if meta["status"] not in ("awaiting_review", "running", "paused"):
                raise ValueError("project cannot change state")
            if action == "pause" and not meta["paused"]:
                return control.pause(self.workbench, goal_id)
            if action == "resume" and meta["paused"]:
                return control.resume_goal(self.workbench, goal_id)
            raise ValueError("project state already changed")

    def advance(self, goal_id):
        with command(self.workbench, goal_id):
            self._check_goal(goal_id)
            self.workbench.advance(goal_id)
            return self.workbench.view(goal_id)

    def _contract(self, t, run, path, key):
        ref = run["input"]["plan_ref"]
        plan = self.plan(ref)
        job = jobs(plan)[t.unit_id]
        template = run_for(ref, digest(plan), t.goal_id, job)
        if (run != template or run_digest(run) != t.run_digest or run["outputs"] != [path]
                or t.capability != CAPS[job["op"]] or bool(t.inputs) != (job["op"] == "index")):
            raise Refusal("UNBOUND_WORK")
        selection = self.selection(key, job)
        clause = ("按预算逐月核对一次性费用、月费与退出费之和，保留超支和并列结果。"
                  if job["op"] == "index" and plan.get("report") == "costs" else "核验指定文件及授权操作的输出摘要")
        return self.store("contract", dict(**selection, scope=scope(key), key=key, outputs=[path], plan_ref=ref,
            plan_hash=digest(plan), plan_digest=t.plan_digest, run_digest=t.run_digest,
            clauses={"content":dict(text=clause, constraints=[])},
            checks={"content":["sha256"]}, expected_sha256=job["expected_sha256"],
            policy_version=plan["policy_version"], max_chars=32768,
            review_required=True, capability=t.capability, dependencies=[list(p) for p in t.inputs]))

    def review(self, lease, artifact_digest, artifacts, *, bundle, evidence):
        contract = self.resolve(bundle["contract_ref"])
        if digest(self.plan(contract["plan_ref"])) != contract["plan_hash"]:
            raise Refusal("STALE_PLAN")
        if contract["experience"]:
            a = lease.appointment
            key = self.key(a.ticket)
            strategy, exp = contract["strategy"], contract["experience"]
            if (not self.reuse or self.reuse(key.copy(), a.member_id, strategy) is not True
                    or self.confirmed(key, a, strategy, exp) != exp):
                raise Refusal("EXPERIENCE_REVOKED")
        return super().review(lease, artifact_digest, artifacts, bundle=bundle, evidence=evidence)

    def _order(self, key, contract):
        return contract["capability"], contract["dependencies"]

    def worker(self, *args, **kwargs):
        token = self.prepared.set({})
        try:
            return super().worker(*args, **kwargs)
        finally:
            self.prepared.reset(token)

    def admit(self, key, data):
        lease, guard, _ = self.active.get()
        ticket = lease.appointment.ticket
        work = self.resolve(data["work_ref"])
        contract = self.resolve(work["contract_ref"])
        ref = contract["plan_ref"]
        state = self.prepared.get()
        if (work["capability"] != ticket.capability or work["dependencies"] != contract["dependencies"]
                or work["write_set"] != work["outputs"] or work["outputs"] != [self._output(key)]
                or work["resources"] != STEP or contract["key"] != key
                or guard(lease) is not True or not valid_until(lease.expires_at)
                or self.delegation.cancelled(ticket) is not False):
            return False
        if contract["rework_of"] and self.rework_evidence(key, contract["strategy"]) != contract["rework_of"]:
            return False
        if contract["experience"] and self.experience(key, contract["strategy"]) != contract["experience"]:
            return False
        if state:
            return (state["order"] == data["request_hash"]
                    and self.authorize_plan(self.scope.copy(), ref) is True)
        plan = self.plan(ref)
        if digest(plan) != contract["plan_hash"]:
            return False
        job = dict(jobs(plan)[ticket.unit_id], sources=contract["materials"])
        ctx = self.resolve(data["context_ref"])
        try:
            value = prepare_input(self.project, job, ctx, ticket, plan)
        except (ValueError, KeyError, TypeError, OSError, Refusal) as exc:
            raise Refusal("INVALID_PROJECT_INPUT") from exc
        if isinstance(value, str) and sha256(value.encode()).hexdigest() != contract["expected_sha256"]:
            raise Refusal("INVALID_PROJECT_INPUT")
        state.update(order=data["request_hash"], value=value)
        return True

    def _invoke(self, key, order, ctx, ws, folder):
        value = self.prepared.get()["value"]
        path = self._output(key)
        cap = order["capability"]
        if cap == "fn.fs.write":
            run = dict(capabilityId=cap, input=dict(path=path, content=value), outputs=[path])
        else:
            (ws / ".material").write_bytes(value)
            run = dict(capabilityId=cap, input=dict(path=".material"), outputs=[path], saveOutput=path)
        try:
            start = monotonic_ns()
            result = execution.invoke(key["invocation_id"], run, ws, folder / "runtime")
            stop = monotonic_ns()
            self.active.get()[2]["interval"] = [start, stop]
            return result
        finally:
            if cap != "fn.fs.write":
                (ws / ".material").unlink()
