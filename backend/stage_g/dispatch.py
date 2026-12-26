"""Single-unit worker for Workbench. No OrgRun, goal loop, shared candidate or budget.

All hooks run in trusted host code. The receiver must enforce the ticket at its own
effect boundary and deduplicate invocation_id. Only local, zero-cost capabilities
are supported here. The resource provider must reserve atomically by invocation,
expire abandoned reservations conservatively and retain unknown charges for reconciliation.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

from stage_e import execution
from stage_e.work_semantics import materialize_run


@dataclass(frozen=True)
class Ticket:
    goal_id: str
    revision: int
    unit_id: str
    attempt_id: str
    invocation_id: str
    station: str
    station_generation: int
    capability: str
    outputs: tuple[str, ...]
    plan_digest: str
    run_digest: str
    inputs: tuple[tuple[str, str], ...]
    group: str | None = None  # consuming unit of a temporary fan-in


@dataclass(frozen=True)
class Appointment:
    ticket: Ticket
    member_id: str
    appointment_id: str
    expires_at: float
    group_lead: str | None = None  # required for subteams, from the member authority


@dataclass(frozen=True)
class Lease:
    appointment: Appointment
    lease_id: str
    expires_at: float


@dataclass(frozen=True)
class Verdict:
    invocation_id: str
    artifact_digest: str
    reviewer_id: str
    approved: bool


def local_receiver(lease, run, candidate, runtime):
    return execution.invoke(lease.appointment.ticket.invocation_id, run, candidate, runtime)


@dataclass(frozen=True)
class Ports:
    appoint: Callable[[Ticket], Appointment | None]
    reserve: Callable[[Appointment], Lease | None]
    authorized: Callable[[Lease], bool]  # live membership, revocation and resource check
    settle: Callable[[Lease, dict], bool]  # idempotent; unknown != release
    review: Callable[[Lease, str, tuple], Verdict | None]  # lookup only; None = pending
    receive: Callable[[Lease, dict, Path, Path], dict] = local_receiver
    cancelled: Callable[[Ticket], bool] = lambda _: False
    parallelism: int = 2
    rework: int = 0  # hard ceiling one, only explicitly proven no-effect failures


def valid_until(deadline):
    return type(deadline) in (int, float) and math.isfinite(deadline) and deadline > time.time()


def check_path(gid, rel):
    if (not isinstance(rel, str) or not rel.startswith(f"work/{gid}/") or "\\" in rel
            or any(s in ("", ".", "..") for s in rel.split("/"))):
        raise ValueError("invalid goal-relative path")
    return rel


def run_digest(run):
    return hashlib.sha256(json.dumps(run, sort_keys=True, allow_nan=False).encode()).hexdigest()


def validate_run(gid, unit):
    run = unit["run"]
    cap = run["capabilityId"]
    if cap not in execution.GRANTED or cap != unit["capability"]:
        raise ValueError("capability mismatch")
    outputs = tuple(check_path(gid, p) for p in run["outputs"])
    if not outputs or len(set(outputs)) != len(outputs):
        raise ValueError("missing or ambiguous write set")
    if run.get("saveOutput") and run["saveOutput"] not in outputs:
        raise ValueError("undeclared saveOutput")
    if cap == "fn.fs.write" and run["input"]["path"] not in outputs:
        raise ValueError("undeclared write")

    material = {}

    def refs(value):
        if isinstance(value, dict):
            if "$artifact" in value:
                path = check_path(gid, value["$artifact"])
                if path.startswith(f"work/{gid}/.semantics/"):
                    material[path] = value["sha256"]
            for v in value.values():
                refs(v)
        elif isinstance(value, list):
            for v in value:
                refs(v)
    refs(run.get("input"))
    return outputs, material


def snapshot(root):
    if root.resolve() != root:
        raise ValueError("indirect workspace")
    files = {}
    for path in root.rglob("*"):
        st = path.lstat()
        if stat.S_ISDIR(st.st_mode):
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("non-private file")
        files[path.relative_to(root).as_posix()] = execution.sha256_file(path)
    return files


def manifest(root, outputs):
    artifacts = []
    for rel in sorted(outputs):
        path = root / rel
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("missing or indirect artifact")
        artifacts.append({"path": rel, "sha256": execution.sha256_file(path), "bytes": path.stat().st_size})
    digest = hashlib.sha256(json.dumps(artifacts, sort_keys=True).encode()).hexdigest()
    return artifacts, digest


def dispatch(ports, lease, run, goal, guard):
    """Return evidence plus private output bytes. Only E can publish them."""
    ticket = lease.appointment.ticket
    sent = False
    try:
        with TemporaryDirectory(dir=goal, prefix=".worker-") as tmp:
            root = Path(tmp) / "candidate"
            (root / "work" / ticket.goal_id).mkdir(parents=True)
            before = dict(ticket.inputs)
            for rel in before:
                src = goal / "files" / check_path(ticket.goal_id, rel)
                if src.resolve() != src or not src.is_file() or src.stat().st_nlink != 1:
                    raise ValueError("invalid source")
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, root / rel, follow_symlinks=False)
            if snapshot(root) != before:
                raise ValueError("unstable snapshot")
            if run_digest(run) != ticket.run_digest:
                raise ValueError("changed work order")
            concrete = materialize_run(run, root)
            if not guard(lease):
                return {"status": "denied"}, {}
            if ports.cancelled(ticket) is not False:
                return {"status": "cancelled"}, {}
            if not valid_until(lease.expires_at) or not valid_until(lease.appointment.expires_at):
                return {"status": "denied"}, {}
            sent = True
            receipt = ports.receive(lease, concrete, root, goal / "runtime" / ticket.invocation_id)
            if (receipt.get("invocationId") != ticket.invocation_id
                    or receipt.get("capabilityId") != ticket.capability):
                raise ValueError("foreign receipt")
            summary = execution.summarize(receipt)
            summary["artifacts"] = []
            if receipt.get("status") == "failed":
                if receipt.get("startConfirmed") is True:
                    summary["startConfirmed"] = True
                summary["retryable"] = receipt.get("noEffect") is True and receipt.get("retryable") is True
                return summary, {}
            if receipt.get("status") != "succeeded" or receipt.get("exitCode") not in (0, None):
                return dict(summary, status="unknown"), {}
            after = snapshot(root)
            changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
            if changed != set(ticket.outputs):
                return dict(summary, status="failed", reason="write_set_mismatch"), {}
            artifacts, digest = manifest(root, ticket.outputs)
            if sorted(receipt["_artifacts"], key=lambda a: a["path"]) != artifacts:
                raise ValueError("artifact evidence mismatch")
            return dict(summary, artifacts=artifacts, artifact_digest=digest), {
                p: (root / p).read_bytes() for p in ticket.outputs}
    except Exception as exc:
        return {"status": "unknown" if sent else "denied", "reason": type(exc).__name__}, {}
