"""Local inventory machine evidence. Never issues a review, signature or acceptance."""
import json
import re
from hashlib import sha256
from itertools import groupby

from batch2_protocol import Refusal, digest
from .project_jobs import MAX_BINARY, read_source

def _kind(host):
    return "change-check" if hasattr(host, "changes") else "inventory-check"


def _duplicate_bytes(project, items):
    """Reread each pinned input once. Keep only one group representative and a peer."""
    groups, rows = [], []
    ordered = sorted(items, key=lambda item: (item["sha256"], item["path"]))
    for _, peers in groupby(ordered, key=lambda item: item["sha256"]):
        paths = []
        first = None
        for item in peers:
            data = read_source(project, item, MAX_BINARY)
            if first is None:
                first = data
            elif data != first:
                raise Refusal("DUPLICATE_BYTES_DIFFER")
            paths.append(item["path"])
            rows.append(dict(ref=item["ref"], sha256=item["sha256"], size=len(data)))
            del data
        if len(paths) > 1:
            groups.append(paths)
    report = dict(filesChecked=len(items), groups=sorted(groups))
    return (json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode(), rows


def _compare(host, key, bundle):
    contract = host.resolve(bundle["contract_ref"])
    if (contract["key"] != key or any(key[k] != host.scope[k] for k in ("org_id", "project_id"))
            or not re.fullmatch(r"g-[0-9a-f]{10}", key["goal_id"])
            or not re.fullmatch(r"i-[0-9a-f]{32}", key["invocation_id"])):
        raise Refusal("WRONG_PROJECT")
    plan = host.plan(contract["plan_ref"])
    if hasattr(host, "changes"):
        from .change_review import compare
        from .proposal_trace import audit
        mandate = host.changes.mandate(key["goal_id"])
        trace = audit(host.changes, mandate, plan)
        return dict(compare(host, key, bundle), authorship=trace)
    if digest(plan) != contract["plan_hash"] or "inventory" not in plan or "jobs" in plan:
        raise Refusal("INVALID_INVENTORY")
    items = plan["inventory"]
    gid, uid = key["goal_id"], key["unit_id"]
    prefix = f"work/{gid}/"
    handover = uid == "index" and plan.get("report") == "handover"
    costs = uid == "index" and plan.get("report") == "costs"
    duplicates = handover or (uid == "index" and plan.get("report") == "duplicates")
    if uid == "index":
        selected = items if duplicates else sorted(items, key=lambda item: item["path"])
        output = prefix + {None: "SHA256SUMS", "handover": "HANDOVER.json", "duplicates": "DUPLICATES.json",
                           "costs": "COSTS.json"}[plan.get("report")]
        materials = [plan["index_ref"]]
        capability = "fn.fs.write"
    else:
        match = re.fullmatch(r"file-([1-9][0-9]*)", uid)
        if not match or int(match[1]) > len(items):
            raise Refusal("INVALID_UNIT")
        selected = [items[int(match[1]) - 1]]
        output = prefix + f"results/{match[1]}.json"
        materials = [selected[0]["ref"]]
        capability = "fn.sha256"
    if (contract["outputs"] != [output] or contract["materials"] != materials
            or contract["capability"] != capability or contract["review_required"] is not True):
        raise Refusal("UNBOUND_WORK")
    host.check_raw_receipt(key, bundle)
    raw = host.raw(key)
    receipt = json.loads(raw)
    if (receipt["status"] != "succeeded" or receipt["invocationId"] != key["invocation_id"]
            or receipt["capabilityId"] != capability):
        raise Refusal("INVALID_RECEIPT")
    # read_source performs Python hashlib verification against each pinned
    # digest using bounded, no-follow traversal. Never reuse the Rust output.
    method = "inventory.python-hashlib.v1"
    extra = {}
    if costs:
        from verification.review_costs import rebuild
        sources, rows = {}, []
        for item in selected:
            data = read_source(host.project, item, 8192)
            sources[item["path"]] = data
            rows.append(dict(ref=item["ref"], sha256=item["sha256"], size=len(data)))
        basis, expected = rebuild(sources)
        if digest(basis) != digest(plan["costBasis"]):
            raise Refusal("CHANGED_COST_BASIS")
        method = "costs.python-integer-window.v1"
    elif duplicates:
        expected, rows = _duplicate_bytes(host.project, items)
        method = "duplicates.python-byte-comparison.v1"
        if handover:
            method = "handover.python-byte-comparison-and-sums.v1"
            sizes = {row["ref"]: row["size"] for row in rows}
            files = {item["path"]: item for item in items}
            extra["byteProof"] = [
                dict(paths=paths, bytesPerFile=sizes[files[paths[0]]["ref"]], identical=True)
                for paths in json.loads(expected)["groups"]
            ]
            lines = "".join(f'{files[name]["sha256"]}  {name}\n' for name in sorted(files))
            combined = {"SHA256SUMS": lines, "DUPLICATES.json": expected.decode("utf-8")}
            expected = (json.dumps(combined, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    else:
        rows = []
        for item in selected:
            data = read_source(host.project, item, MAX_BINARY)
            rows.append(dict(ref=item["ref"], sha256=item["sha256"], size=len(data)))
        if uid == "index":
            expected = "".join(f'{item["sha256"]}  {item["path"]}\n' for item in selected).encode()
        else:
            if receipt["output"] != rows[0]["sha256"]:
                raise Refusal("INVENTORY_MISMATCH")
            expected = json.dumps(rows[0]["sha256"]).encode()
    checksum = sha256(expected).hexdigest()
    if (contract["expected_sha256"] != checksum or host.resolve(bundle["manifest_ref"]) != {output: checksum}
            or read_source(host.workbench.gdir(gid) / "files", dict(path=output, sha256=checksum),
                           len(expected)) != expected):
        raise Refusal("INVENTORY_MISMATCH")
    # E rereads the private candidate and D authenticates all bound records.
    if host.evaluate(key, bundle)["machine"] != "pass":
        raise Refusal("CHECK_FAILED")
    return dict(method=method, key=key, bundle=bundle, inputs=rows,
                receipt_sha256=sha256(raw).hexdigest(), output_sha256=checksum, **extra)


def check_inventory(host, key, bundle):
    """Return an immutable machine-check reference. Never pass it as D.review_ref."""
    try:
        evidence = _compare(host, key, bundle)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise Refusal("INVENTORY_CHECK_UNAVAILABLE") from exc
    return host.store(_kind(host), evidence)


def verify_inventory(host, ref):
    """Reauthorize and independently recheck a previously stored record."""
    try:
        record = host.resolve(ref)
        return (digest([_kind(host), record]) == ref and
                _compare(host, record["key"], record["bundle"]) == record)
    except (Refusal, KeyError, TypeError, ValueError, OSError):
        return False


def _request(host, check_ref):
    """Only a host-pinned public key and identity can be used for this project."""
    from verification.core import GoalVersion

    trust = host.trusted_reviewer
    identity = {k: trust[k] for k in ("member", "instance", "family")}
    if (not all(isinstance(v, str) and v.strip() for v in identity.values())
            or not re.fullmatch("[0-9a-f]{64}", trust["public_key"])):
        raise Refusal("INVALID_REVIEWER")
    check = host.resolve(check_ref)
    if digest([_kind(host), check]) != check_ref:
        raise Refusal("INVALID_CHECK")
    bundle, key = check["bundle"], check["key"]
    contract = host.resolve(bundle["contract_ref"])
    goal = GoalVersion(key["revision"], contract["clauses"])
    if contract["key"] != key or set(goal.clauses) != {"content"}:
        raise Refusal("INVALID_REVIEW_SCOPE")
    request = dict(protocol="zhan.inventory.approval.v1", scope=host.scope,
                   signing_means="I independently verified this exact inventory candidate and approve it. "
                                 "This does not constitute user acceptance.",
                   public_key=trust["public_key"], reviewer=identity,
                   check_ref=check_ref, check=check, clauses=goal.clauses,
                   plan_ref=contract["plan_ref"], output=contract["outputs"])
    if hasattr(host, "changes"):
        plan = host.plan(contract["plan_ref"])
        if (check["method"] != "changes.python-literal-splice.v1"
                or check["authorship"]["trial"] != plan["trial"]):
            raise Refusal("INVALID_DEVELOPMENT_REVIEW")
        request.update(protocol="zhan.development.approval.v1",
                       signing_means="I independently checked the trial, its evidence and the exact "
                                     "written change against this goal. This is not user acceptance.",
                       original=plan["objective"], acceptance=plan["acceptance"],
                       baseline=plan["source"], trial=plan["trial"])
    payload = json.dumps(request, sort_keys=True, ensure_ascii=False, indent=2).encode() + b"\n"
    if key["unit_id"] == "index" and host.plan(contract["plan_ref"]).get("report") == "duplicates":
        from .review_supplement import supplement
        payload = supplement(host, request, payload)
    fields = dict(reviewer=identity, candidate_ref=bundle["candidate_ref"], contract_ref=bundle["contract_ref"],
                  history_ref=bundle["history_ref"], covered=["content"], clause_hashes=goal.clause_hashes,
                  reviewed_deleted=[], substitute=False, check_ref=check_ref)
    return key, payload, fields


def _verified(host, payload, signature):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(host.trusted_reviewer["public_key"]))
        verifier.verify(signature, payload)
        return True
    except (InvalidSignature, ValueError):
        return False


def authenticate_review(host, key, ref, obj):
    """D's trust hook. Reconstruct the signed bytes under the current trust binding."""
    if not getattr(host, "trusted_reviewer", None):
        return False
    try:
        subject, payload, fields = _request(host, obj["check_ref"])
        signature = bytes.fromhex(obj["signature"])
        return (subject == key and digest(["review", obj]) == ref
                and obj == dict(fields, signature=signature.hex(), verdict="pass")
                and _verified(host, payload, signature))
    except (Refusal, KeyError, TypeError, ValueError, OSError):
        return False


def review_for(host, key, bundle):
    """Export the exact bytes to inspect. Import only a detached Ed25519 signature."""
    import os
    import stat
    from tempfile import NamedTemporaryFile
    from .local_project import records_read_only

    check_ref = check_inventory(host, key, bundle)
    if not getattr(host, "trusted_reviewer", None):
        return None
    _, payload, fields = _request(host, check_ref)
    folder = host.root / "review-requests"
    read_only=records_read_only()
    if not read_only:
        folder.mkdir(mode=0o700, exist_ok=True)
    elif not folder.is_dir():
        raise Refusal("MISSING_REVIEW_DIRECTORY")
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise Refusal("INVALID_REVIEW_DIRECTORY")
    path = folder / (sha256(payload).hexdigest() + ".json")
    try:
        if not path.exists():
            if read_only:
                raise Refusal("MISSING_REVIEW_REQUEST")
            with NamedTemporaryFile(dir=folder) as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
                os.link(stream.name, path)
    except FileExistsError:
        if not path.is_file():
            raise Refusal("INVALID_REVIEW_REQUEST")
    if read_source(folder, dict(path=path.name, sha256=path.stem), len(payload)) != payload:
        raise Refusal("CHANGED_REVIEW_REQUEST")
    try:
        fd = os.open(path.with_suffix(".sig"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != 64:
            return None
        signature = stream.read(65)
    if not _verified(host, payload, signature):
        return None
    return host.store("review", dict(fields, signature=signature.hex(), verdict="pass"))
