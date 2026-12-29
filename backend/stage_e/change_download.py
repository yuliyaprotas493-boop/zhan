"""Create a read-only pair of source trees for the verified version the owner selected."""
import re

from batch2_protocol import Refusal
from .change_set import patches
from .handoff import split_verdicts
from .orchestrator import read_json
from .project_acceptance import _verified
from .project_jobs import jobs
from .project_sources import read_source, MAX_TEXT
from .request_identity import command
from .ts_preflight import inspection_scope


def _require(condition):
    if not condition:
        raise Refusal("CHANGE_DOWNLOAD_UNAVAILABLE")


def _collect(project, root, gid, inventory, plan, receipts):
    # Reconstruct the signed plan from the original source. Only actual Rust
    # outputs named in that plan and the corresponding reviewed receipts leave.
    patches(project, inventory, plan["jobs"])
    original = {item["ref"]:item for item in inventory}
    result = {}
    for uid, job in jobs(plan).items():
        if uid == "index":
            continue
        ref, = job["sources"]
        source = original[ref]
        path = source["path"]
        _require(job["op"]=="replace" and job["output"]=="candidate/"+path and path not in result)
        artifact, = receipts[uid]["artifacts"]
        _require(artifact["path"] == f'work/{gid}/{job["output"]}'
                 and artifact["sha256"] == job["expected_sha256"])
        result[path] = (read_source(project,source,MAX_TEXT),read_source(root,artifact,MAX_TEXT))
    return result


def download(host, gid, body, *, proof=False, trial_copy=False):
    """No user-supplied path, no dispatch, no approval and no change to the source project."""
    _require(hasattr(host,"changes") and re.fullmatch(r"g-[0-9a-f]{10}",gid))
    _require(not (proof and trial_copy))
    _require(not (proof or trial_copy) or (getattr(host.changes,"commissioned",False) and host.rehearsal is False))
    _require(type(body) is dict and set(body)=={"capsuleSha256","trial"}
             and all(type(v) is str and re.fullmatch("[0-9a-f]{64}",v) for v in body.values()))
    wb = host.workbench
    # A second owner window can be downloading the same signed version. Wait
    # for the lock only. Recheck every binding and byte in the new turn.
    with command(wb,gid,wait=15), inspection_scope():
        host._check_goal(gid)
        directory = wb.gdir(gid)
        capsule = body["capsuleSha256"]
        _require((directory/"meta.json").is_file())
        meta = wb.meta(gid)
        _require(meta["status"]=="completed" and (meta.get("capsule") or {}).get("integrity")==capsule
                 and _verified(host,directory,capsule))
        host.changes.validate(meta)
        ref = meta["proposal"]["units"][0]["run"]["input"]["plan_ref"]
        plan = host.plan(ref)
        _require(plan["trial"]==body["trial"])
        files = _collect(host.project,directory/"files",gid,host.changes.base["inventory"],plan,meta["receipts"])
        from .change_archive import archive
        payload = archive(files,plan["trial"])
        if proof or trial_copy:
            from verification.delivery_packet import build
            payload = build(directory.parent.parent,gid,payload,host.trusted_reviewer,trial_copy=trial_copy)
        report = read_json(directory/"verification-report.json",{})
        verdict = split_verdicts(wb,meta,report,recheck=True)
        _require(verdict["task_passed"] and verdict["integrity_passed"]
                 and _verified(host,directory,capsule) and wb.meta(gid)==meta
                 and host.changes.current(host.changes.mandate(gid)))
        host._check_goal(gid)
        return payload
