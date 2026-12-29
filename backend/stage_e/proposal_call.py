"""A proposal consumes a real appointment, budget and scoped context. It cannot write the project."""
from contextvars import ContextVar
import errno
import fcntl
import os
from hashlib import sha256
import json
import socket
import time

from batch2_protocol import Refusal, digest
from .batch2_dispatch import call
from .local_project import _publish
from .offline_inference import CONTEXT, TIMEOUT, decode, request, generate
from .proposal_trace import check_call, key_for, responsible

ACTIVE = ContextVar("local-proposal", default=None)


def resources(tokens):
    return [dict(pool_id="proposal", unit="steps", amount=1),
            dict(pool_id="proposal", unit="tokens", amount=tokens)]


class ProposalCall:
    def __init__(self, manager, mandate, attempt, number, role, req):
        self.manager, self.host = manager, manager.host
        self.mandate, self.req = mandate, req
        self.seat = mandate["team"][role]
        self.member = self.seat["holder"]
        self.db = manager.registry
        self.gid = mandate["goal"]
        unit = f"proposal-{attempt}-{number}"
        self.key = key_for(manager, self.gid, unit)
        self.folder = self.host.workbench.gdir(self.gid) / unit
        self.expires = int(time.time()) + TIMEOUT + 60
        self.control = self.lease = self.order = None
        self.sent = False

    def permitted(self):
        if time.time() >= self.expires or not self.manager.current(self.mandate, in_flight=self.sent):
            return False
        if self.control:
            if not call(self.host.ports, self.key, "C", "check", **self.control)["current"]:
                return False
            if self.lease and self.lease.get("expires_at", 0) - time.time() < 25:
                self.lease = self.db.renew_control(self.lease)
        return True

    def policy(self, key, binding):
        if key != self.key or binding != self.spec or self.permitted() is not True:
            return None
        src = self.material
        info = dict(required=True, version=1, trust="host", domain="project", origin="explicit",
                    digest=digest(self.host.resolve(src)), expires=self.expires, conflict=False,
                    ancestors=self.manager.lineage(self.mandate))
        return dict(key=key, binding=binding, epoch=self.control["epoch"], runtime_id=key["invocation_id"],
                    model_id=self.manager.model, expires=self.expires, sources={src:info})

    def admit(self, key, data):
        return (key == self.key and self.order and data["work_ref"] == self.ref
                and data["context_ref"] == self.ctx and self.permitted())

    def receive(self, key, order, ctx):
        if (key != self.key or self.order != order or ctx != self.host.resolve(self.ctx)
                or json.loads(ctx["text"]) != self.req):
            raise Refusal("STALE_PROPOSAL")
        self.sent = True
        result = generate(self.manager.engine, self.req, current=self.permitted)
        if result["engine"] != self.manager.config["engine"] or result["request"] != digest(self.req):
            raise Refusal("PROPOSAL_BINDING_CHANGED")
        try:
            decode(result["raw"])
            state = "succeeded"
        except (ValueError, TypeError):
            state = "failed"
        receipt = dict(**result, invocationId=key["invocation_id"], goalId=self.gid,
                       capabilityId="local.code.proposal", status=state)
        path = self.host.folder(key) / "runtime/receipts"
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
        _publish(path / (key["invocation_id"] + ".json"), receipt)
        return dict(invocation_id=key["invocation_id"], provider_id="offline-" + digest(receipt), state=state,
                    usage=resources(result["counts"]["total"]), receipt_sha256=sha256(self.host.raw(key)).hexdigest())

    def _dispatch(self, assignment):
        host, k = self.host, self.key
        self.material = host.store("source", dict(text=json.dumps(self.req, ensure_ascii=False)))
        self.spec = dict(member_id=self.member, assignment_ref=assignment, purpose="change-proposal", policy_version=1)
        info = call(host.ports, k, "F", "compile", **self.spec, material_refs=[self.material], max_chars=65536)
        self.ctx = info["context_ref"]
        order = dict(**self.spec, key=k, clause_refs=[digest(self.mandate)], capability="local.code.proposal",
                     outputs=["proposal.json"], write_set=["proposal.json"], dependencies=[],
                     inputs=info["source_refs"], resources=resources(CONTEXT))
        self.order = order
        self.ref = host.store("order", order)
        _publish(self.folder / "bound.json", dict(key=k, order=self.ref, context=self.ctx))
        self.manager.queue.publish(dict(goalId=self.gid))
        result = call(host.ports, k, "A", "dispatch", **self.control, work_ref=self.ref,
                      context_ref=self.ctx, resources=order["resources"], request_hash=digest([order, self.ctx]))
        raw = host.raw(k)
        checksum = sha256(raw).hexdigest()
        if checksum != host.resolve(result["receipt_ref"])["raw"]["receipt_sha256"]:
            raise Refusal("RECEIPT_CHANGED")
        src = f'stage-e://{self.gid}/runtime/receipts/{k["invocation_id"]}'
        self.db.record_execution_receipt(self.lease["assignment_id"], self.lease, source_system="stage-e",
            source_ref=src, receipt_bytes=raw, outcome=result["state"], action_label="local.code.proposal",
            evidence=[dict(kind="task_receipt",ref=src,sha256=checksum)])
        _publish(self.folder / "settled.json", result)
        return decode(json.loads(raw)["raw"])

    def run(self):
        host, k = self.host, self.key
        if not self.permitted():
            raise Refusal("MEMBER_OR_GRANT_CHANGED")
        if os.path.lexists(self.folder):
            result, _ = check_call(self.manager, self.mandate, k, expected=self.req)
            return decode(result["raw"])
        if call(host.ports, k, "B", "lookup")["state"] != "absent":
            raise Refusal("PROPOSAL_ALREADY_CLAIMED")
        self.folder.mkdir(mode=0o700)
        task = self.db.assign_task(self.member, k["project_id"], self.gid, unit_ref=k["unit_id"],
                                  authority_ref=digest(self.mandate))
        ref = host.store("assignment", dict(**k, assignment_id=task["assignment_id"],
                          runtime_id=k["invocation_id"], model_id=self.manager.model, expires=self.expires))
        token = ACTIVE.set(self)
        try:
            grant = call(host.ports, k, "C", "acquire", member_id=self.member, assignment_ref=ref, expected_epoch=0)
            self.control = {s:grant[s] for s in ("member_id","epoch","control_lease_id")}
            self.lease = host.ports["C"].target.proof(k,self.control)
            self.lease = self.db.renew_control(self.lease)
            return self._dispatch(ref)
        finally:
            ACTIVE.reset(token)
            state = call(host.ports,k,"B","lookup")["state"]
            # Recording a terminal execution receipt already returns the controller.
            # An unaccounted or unlinked dispatch must stay fenced for reconciliation.
            if self.control and state in ("released", "absent"):
                call(host.ports,k,"C","release",**self.control)


def _cpu_address():
    # Linux abstract names are scoped to a network namespace. Use the effective
    # UID rather than HOME, which can differ between isolated trial processes.
    return f"\0zhan.stage-e.proposal.cpu.{os.geteuid()}"


def inference(manager, mandate, attempt):
    number = 0

    def infer(system, user, schema, max_tokens):
        nonlocal number
        number += 1
        if number > 4:
            raise Refusal("PROPOSAL_CALL_LIMIT")
        req = request(system, user, schema, max_tokens, engine=manager.config["engine"])
        if os.path.lexists(manager.wb.gdir(mandate["goal"])/f"proposal-{attempt}-{number}"):
            # Replaying a recorded result does not require the physical model.
            key = key_for(manager,mandate["goal"],f"proposal-{attempt}-{number}")
            return decode(check_call(manager,mandate,key,expected=req)[0]["raw"])
        # Each local model uses four CPU threads. Claim the user's CPU slot,
        # then the engine directory, both without blocking. Never listen or
        # send data. No assignment, reservation or lock survives a wait.
        # The sole proposal worker owns this transient hint. The view still
        # checks the active goal, mandate, attempt and any outstanding calls.
        queue, gid = manager.queue, mandate["goal"]

        queued = False

        def waiting(value):
            nonlocal queued
            if queued != value:
                queued = value
                queue.compute_wait = (gid, attempt) if value else None
                queue.publish(dict(goalId=gid))

        fd = os.open(manager.engine, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            while manager.current(mandate):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cpu:
                    try:
                        cpu.bind(_cpu_address())
                    except OSError as exc:
                        if exc.errno != errno.EADDRINUSE:
                            raise
                    else:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            directory_ready = False
                        else:
                            directory_ready = True
                        if directory_ready:
                            waiting(False)
                            return ProposalCall(manager, mandate, attempt, number, responsible(req), req).run()
                waiting(True)
                if queue.stopping.wait(0.2):
                    break
            raise Refusal("INACTIVE_MANDATE")
        finally:
            os.close(fd)  # Only our own open file description can be released.
            waiting(False)
    return infer
