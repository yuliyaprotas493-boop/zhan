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
from .project_jobs import CAPS, jobs, prepare_input, proposal


class ProjectHost(ProjectLearning, Core):
    """One host per authorized project. No network, source writes or signature generation."""
    capabilities = tuple(set(CAPS.values()))

    def __init__(self, root, *, project, authorize_plan, authorize_rework=None, reuse=None, **deps):
        self.project = Path(project).resolve(strict=True)
        root = Path(root).resolve()
        if (not self.project.is_dir() or root.is_relative_to(self.project)
                or self.project.is_relative_to(root) or not callable(authorize_plan)):
            raise ValueError("require disjoint private and project directories and trusted authority")
        self.authorize_plan = authorize_plan
        self.authorize_rework, self.reuse = authorize_rework, reuse
        self.prepared = ContextVar("project_input")
        super().__init__(root / "private", contract_for=self._unused, **deps)
        self.delegation = replace(self.delegation, rework=int(callable(authorize_rework)))
        self.scope["project_root_digest"] = digest(str(self.project))
        self.workbench = Workbench(root / "goals", delegation=self.delegation)

    def key(self, ticket):
        key = super().key(ticket)
        key.pop("project_root_digest")
        return key

    def _unused(self, ticket):
        raise Refusal("PROJECT_PLAN_REQUIRED")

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
        plan = self.plan(plan_ref)
        if not request_id:
            raise ValueError("request_id required")
        return self.workbench.submit(plan["objective"], proposal(plan_ref, plan), request_id=request_id)

    def advance(self, goal_id):
        self.workbench.advance(goal_id)
        return self.workbench.view(goal_id)

    def _contract(self, t, run, path, key):
        ref = run["input"]["plan_ref"]
        plan = self.plan(ref)
        job = jobs(plan)[t.unit_id]
        template = next(u for u in proposal(ref, plan, t.goal_id)["units"] if u["id"] == t.unit_id)
        if (run != template["run"] or run_digest(run) != t.run_digest or run["outputs"] != [path]
                or t.capability != CAPS[job["op"]] or bool(t.inputs) != bool(template["dependsOn"])):
            raise Refusal("UNBOUND_WORK")
        selection = self.selection(key, job)
        return self.store("contract", dict(**selection, scope=scope(key), key=key, outputs=[path], plan_ref=ref,
            plan_hash=digest(plan), plan_digest=t.plan_digest, run_digest=t.run_digest,
            clauses={"content":dict(text="核验指定文件及授权操作的输出摘要", constraints=[])},
            checks={"content":["sha256"]}, expected_sha256=job["expected_sha256"],
            policy_version=plan["policy_version"], max_chars=32768,
            review_required=True, capability=t.capability, dependencies=[list(p) for p in t.inputs]))

    def review(self, lease, artifact_digest, artifacts, *, bundle, evidence):
        contract = self.resolve(bundle["contract_ref"])
        if digest(self.plan(contract["plan_ref"])) != contract["plan_hash"]:
            raise Refusal("STALE_PLAN")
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
            value = prepare_input(self.project, job, ctx, ticket)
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
