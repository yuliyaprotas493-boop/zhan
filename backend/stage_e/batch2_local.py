"""Trusted in-process, single-unit text artifact path. No listener or automatic approval."""
import hashlib
import re
from pathlib import Path

from batch2_protocol import Refusal, digest, scope
from .batch2_dispatch import call
from .batch2_host import Assembly
from . import execution, admission_refusal


STEP = [{"pool_id":"execution","unit":"steps","amount":1}]


class LocalUnit:
    """Use a private root per host. Callers supply immutable records and current authority."""
    def __init__(self, root, *, authorize, store, resolve, policy, authenticate, family, step_cap, member_root=None,
                 proposal_calls=0):
        self.root = Path(root).resolve()
        self.store, self.resolve = store, resolve
        limits = {("execution","steps"):step_cap}
        tokens = 0
        if proposal_calls:
            from .offline_inference import CONTEXT
            if type(proposal_calls) is not int or not 1 <= proposal_calls <= 64:
                raise ValueError("invalid proposal budget")
            limits[("proposal","steps")] = proposal_calls
            tokens = proposal_calls * CONTEXT
        self.assembly = Assembly(self.root, authorize=authorize, store=store, resolve=resolve, extra={
            "A": dict(receive=self.receive, admit=self.admit),
            "B": dict(token_cap=tokens, resource_caps=limits),
            "C": dict(model_family=family, member_root=member_root), "D": dict(authenticate=authenticate),
            "E": dict(workspace=self.workspace), "F": dict(policy=policy)})
        self.ports = self.assembly.ports

    def folder(self, key):
        return self.root / "units" / digest(key)

    def workspace(self, key, ref):
        if ref != digest(["workspace",key]):
            raise Refusal("WRONG_WORKSPACE")
        return self.folder(key) / "candidate"

    def _output(self, key):
        return "result.txt"

    def admit(self, key, data):
        work = self.resolve(data["work_ref"])
        ctx = self.resolve(data["context_ref"])
        contract = self.resolve(work["contract_ref"])
        return (work["capability"] == "fn.fs.write" and work["dependencies"] == []
                and work["write_set"] == work["outputs"] == contract["outputs"] == [self._output(key)]
                and contract["scope"] == scope(key) and work["resources"] == STEP
                and hashlib.sha256(ctx["text"].encode()).hexdigest() == contract["expected_sha256"])

    def _order(self, key, contract):
        return "fn.fs.write", []

    def _invoke(self, key, order, ctx, ws, folder):
        run = dict(capabilityId="fn.fs.write", input=dict(path=self._output(key), content=ctx["text"]),
                   outputs=[self._output(key)])
        return execution.invoke(key["invocation_id"], run, ws, folder / "runtime")

    def receive(self, key, order, ctx):
        folder = self.folder(key)
        ws = folder / "candidate"
        ws.mkdir(parents=True, exist_ok=False)
        inv = key["invocation_id"]
        result = self._invoke(key, order, ctx, ws, folder)
        if result.get("status") == "resource_rejected":
            return admission_refusal.capture(self, key, order["capability"], result)
        raw = execution.read_receipt(inv,folder / "runtime")
        if raw["status"] != result["status"] or raw["capabilityId"] != order["capability"]:
            raise ValueError("runtime mismatch")
        return dict(invocation_id=raw["invocationId"],provider_id="local-"+digest(key),
                    state=raw["status"],usage=STEP,receipt_sha256=hashlib.sha256(self.raw(key)).hexdigest())

    def raw(self,key):
        return (self.folder(key) / "runtime" / "receipts" / (key["invocation_id"]+".json")).read_bytes()

    def run(self, key, contract_ref, assignment_ref, member_id, *, expected_epoch=0):
        """Each key is allocated durably by the host. Never create a retry here."""
        for field in ("goal_id","invocation_id"):
            if not re.fullmatch("[A-Za-z0-9_-][A-Za-z0-9_.:-]{0,159}",key[field]):
                raise Refusal("INVALID_IDENTIFIER")
        contract = self.resolve(contract_ref)
        if (contract["scope"] != scope(key) or contract["outputs"] != [self._output(key)]
                or contract["checks"] != {"content":["sha256"]} or set(contract["clauses"]) != {"content"}):
            raise Refusal("UNSUPPORTED_CONTRACT")
        if call(self.ports,key,"B","lookup")["state"] != "absent":
            raise Refusal("ID_CONFLICT")
        binding = dict(member_id=member_id,assignment_ref=assignment_ref)
        grant = call(self.ports,key,"C","acquire",expected_epoch=expected_epoch,**binding)
        control = {x:grant[x] for x in ("member_id","epoch","control_lease_id")}
        c = self.ports["C"].target
        try:
            lease = c.proof(key,control)
            if lease["assignment_id"] != self.resolve(assignment_ref)["assignment_id"]:
                raise Refusal("WRONG_ASSIGNMENT")
            spec = dict(**binding,purpose="implementation",policy_version=contract["policy_version"])
            ctx = call(self.ports,key,"F","compile",**spec,material_refs=contract["materials"],
                       max_chars=contract["max_chars"])
            capability, dependencies = self._order(key, contract)
            order = dict(**spec,key=key,contract_ref=contract_ref,clause_refs=[contract_ref],
                         capability=capability,outputs=contract["outputs"],write_set=contract["outputs"],
                         dependencies=dependencies,inputs=ctx["source_refs"],resources=STEP)
            ref = self.store("order",order)
            result = call(self.ports,key,"A","dispatch",**control,work_ref=ref,context_ref=ctx["context_ref"],
                          resources=STEP,request_hash=digest([order,ctx["context_ref"]]))
        except Exception:
            # Never return an ambiguous in-flight lease to the pool.
            if call(self.ports,key,"B","lookup")["state"] in ("absent","released"):
                call(self.ports,key,"C","release",**control)
            raise
        saved = self.resolve(result["receipt_ref"])
        if "refusal_ref" in saved["raw"]:
            admission_refusal.verify(self, key, capability, result["receipt_ref"])
            bill = call(self.ports,key,"B","lookup")
            if (result["state"] != "failed" or saved["request_hash"] != digest([order,ctx["context_ref"]])
                    or bill["state"] != "settled" or bill["usage"] != admission_refusal.NO_STEP):
                raise Refusal("UNCONFIRMED_ADMISSION")
            call(self.ports,key,"C","release",**control)
            return dict(result, refused=True)
        raw = self.raw(key)
        source = "stage-e://"+key["goal_id"]+"/runtime/receipts/"+key["invocation_id"]
        checksum = hashlib.sha256(raw).hexdigest()
        if checksum != saved["raw"]["receipt_sha256"]:
            raise Refusal("RECEIPT_CHANGED")
        c.registry(key["org_id"]).record_execution_receipt(lease["assignment_id"],lease,source_system="stage-e",
            source_ref=source,receipt_bytes=raw,outcome=result["state"],
            evidence=[dict(kind="task_receipt",ref=source,sha256=checksum)])
        if result["state"] != "succeeded":
            return result
        ws = digest(["workspace",key])
        snap = call(self.ports,key,"E","snapshot",workspace_ref=ws,controlled=False)
        verified = call(self.ports,key,"E","verify",workspace_ref=ws,**snap)
        if not verified["matched"]:
            raise Refusal("ARTIFACT_CHANGED")
        history = call(self.ports,key,"C","history")
        candidate = self.store("candidate",dict(key=key,contract_ref=contract_ref,deleted=[],
                               receipt_ref=result["receipt_ref"],**verified))
        passed = self.resolve(snap["manifest_ref"]) == {self._output(key): contract["expected_sha256"]}
        check = self.store("tool",dict(candidate_ref=candidate,contract_ref=contract_ref,
                            clause_id="content",kind="sha256",passed=passed))
        bundle = dict(contract_ref=contract_ref,candidate_ref=candidate,**snap,
                      evidence_refs=[check],history_ref=history["history_ref"])
        return dict(**result,bundle=bundle,verdict=self.evaluate(key,bundle))

    def evaluate(self,key,bundle,*,review_ref=None,acceptance_ref=None):
        check = call(self.ports,key,"E","verify",workspace_ref=digest(["workspace",key]),
                     manifest_ref=bundle["manifest_ref"],artifact_digest=bundle["artifact_digest"])
        if not check["matched"]:
            raise Refusal("ARTIFACT_CHANGED")
        if call(self.ports,key,"C","history")["history_ref"] != bundle["history_ref"]:
            raise Refusal("HISTORY_CHANGED")
        return call(self.ports,key,"D","evaluate",**bundle,review_ref=review_ref,acceptance_ref=acceptance_ref)
