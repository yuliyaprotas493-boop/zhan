"""Independent, read-only comparison of a local change unit. Never issue an approval."""
from hashlib import sha256
import json
import re
import unicodedata

from batch2_protocol import Refusal, digest, scope
from .project_sources import MAX_TEXT, read_source, safe_path

_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _require(condition):
    if not condition:
        raise Refusal("CHANGE_MISMATCH")


def _record(host, kind, ref):
    item = host.resolve(ref)
    _require(digest([kind, item]) == ref)
    return item


def _splice(raw, edits):
    """Locate each original byte span independently; replace right to left, not via job.old."""
    offsets = []
    for edit in edits:
        old, new = edit["old"].encode(), edit["new"].encode()
        start = raw.find(old)
        _require(old and old != new and 0 <= start == raw.rfind(old))
        offsets.append((start, start + len(old), new))
    result = raw
    right = len(raw)
    last = max(end for _, end, _ in offsets)
    for start, end, replacement in sorted(offsets, reverse=True):
        _require(end <= right)
        result = result[:start] + replacement + result[end:]
        right = start
    _require(result != raw and len(result) <= MAX_TEXT and
             not _CONTROLS.search(result.decode()))
    return raw[right:last].decode(), result[right:len(result) - (len(raw) - last)].decode(), result


def _rebuild(host, plan, base):
    entry = _record(host, "proposal", plan["proposal"])
    proposal = entry["result"]
    edits = proposal["edits"]
    _require(proposal["acceptance"] == plan["acceptance"] and type(edits) is list and 1 <= len(edits) <= 8)
    grouped = {}
    for edit in edits:
        _require(type(edit) is dict and edit.keys() == {"path", "old", "new"} and
                 all(type(s) is str and len(s) <= MAX_TEXT for s in edit.values()))
        grouped.setdefault(safe_path(edit["path"]), []).append(edit)
    _require(1 <= len(grouped) <= base["development"]["files"] <= 4)
    files, aliases = {}, set()
    inventory = base["inventory"]
    _require(type(inventory) is list and 1 <= len(inventory) <= 99)
    for item in inventory:
        name = safe_path(item["path"])
        alias = unicodedata.normalize("NFC", name.casefold())
        _require(alias not in aliases and item.keys() == {"path", "sha256", "ref"})
        aliases.add(alias)
        source = dict(path=name, sha256=item["sha256"])
        _require(_record(host, "source", item["ref"]) == dict(text=json.dumps(source, sort_keys=True)))
        raw = read_source(host.project, source, MAX_TEXT)
        if name in grouped:
            _require(raw and not _CONTROLS.search(raw.decode()))
            old, new, value = _splice(raw, grouped[name])
            job = dict(op="replace", sources=[item["ref"]], output=safe_path("candidate/" + name),
                       old=old, new=new, expected_sha256=sha256(value).hexdigest())
            files[name] = job, value, dict(ref=item["ref"], sha256=item["sha256"], size=len(raw))
    _require(files.keys() == grouped.keys())
    rows = [files[name] for name in sorted(files)]
    _require(plan["jobs"] == [job for job, _, _ in rows])
    units = {f"file-{n}": (job, value, [row]) for n, (job, value, row) in enumerate(rows, 1)}
    if len(rows) > 1:
        _require(_record(host, "source", base["index_ref"]) == dict(text=json.dumps({"index": True})))
        index = {job["output"]: sha256(value).hexdigest() for job, value, _ in rows}
        value = (json.dumps(index, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
        job = dict(op="index", sources=[base["index_ref"]], output="manifest.json",
                   expected_sha256=sha256(value).hexdigest())
        units["index"] = job, value, [row for _, _, row in rows]
    return units


def _exact(root, outputs):
    """No extra published file or indirect branch may accompany a completed candidate."""
    children = {}
    for name in outputs:
        part, sep, rest = name.partition("/")
        children.setdefault(part, [])
        if sep:
            children[part].append(rest)
    _require(root.resolve(strict=True) == root and {p.name for p in root.iterdir()} == children.keys())
    for part, names in children.items():
        if names:
            _exact(root / part, names)


def _written(host, key, bundle, ref, plan, unit, deps, row):
    job, value, _ = unit
    path = f'work/{key["goal_id"]}/' + job["output"]
    checksum = sha256(value).hexdigest()
    contract = _record(host, "contract", bundle["contract_ref"])
    _require(contract["key"] == key and contract["scope"] == scope(key)
             and contract["plan_ref"] == ref and contract["plan_hash"] == digest(plan)
             and contract["outputs"] == [path] and contract["materials"] == job["sources"]
             and contract["operation"] == job["op"] and contract["capability"] == "fn.fs.write"
             and contract["dependencies"] == deps and contract["review_required"] is True
             and contract["expected_sha256"] == checksum)
    # A sibling can refresh the history reference before review. The write itself is immutable.
    artifacts = [dict(path=path, sha256=checksum, bytes=len(value))]
    work_digest = sha256(json.dumps(artifacts, sort_keys=True).encode()).hexdigest()
    _require(all(row[k] == key[k] for k in ("goal_id", "revision", "unit_id", "attempt_id", "invocation_id"))
             and all(row["bundle"][k] == v for k, v in bundle.items() if k != "history_ref")
             and row["plan_digest"] == contract["plan_digest"] and row["run_digest"] == contract["run_digest"]
             and row["outputs"] == [path] and row["inputs"] == deps
             and row["receiver"]["artifacts"] == artifacts
             and row["receiver"]["artifact_digest"] == row["artifact_digest"] == work_digest)
    manifest = {path: checksum}
    _require(_record(host, "manifest", bundle["manifest_ref"]) == manifest
             and bundle["artifact_digest"] == digest(manifest))
    candidate = _record(host, "candidate", bundle["candidate_ref"])
    _require(candidate == dict(key=key, contract_ref=bundle["contract_ref"], deleted=[], matched=True,
                               manifest_ref=bundle["manifest_ref"], artifact_digest=digest(manifest),
                               receipt_ref=candidate["receipt_ref"]))
    proof = _record(host, "receipt", candidate["receipt_ref"])
    iid = key["invocation_id"]
    _require(re.fullmatch("i-[0-9a-f]{32}", iid) and proof["key"] == key
             and proof["raw"]["invocation_id"] == iid and proof["raw"]["state"] == "succeeded")
    root = host.folder(key)
    _require(root.resolve(strict=True) == root)
    raw = read_source(root, dict(path=f"runtime/receipts/{iid}.json",
                                 sha256=proof["raw"]["receipt_sha256"]), MAX_TEXT)
    host.check_raw_receipt(key, bundle)
    receipt = json.loads(raw)
    _require(receipt["contract"] == "gen-runtime/1" and receipt["invocationId"] == iid
             and receipt["status"] == "succeeded" and receipt["capabilityId"] == "fn.fs.write"
             and receipt["workspace"] == str(root / "candidate")
             and type(receipt["output"]["bytes"]) is int
             and receipt["output"] == {"path": path, "bytes": len(value)})
    _require(all(receipt[k] == row["receiver"][k] for k in
                 ("invocationId", "capabilityId", "tier", "status", "sandbox")))
    _exact(root / "candidate", [path])
    for folder in (root / "candidate", host.workbench.gdir(key["goal_id"]) / "files"):
        _require(folder.resolve(strict=True) == folder and
                 read_source(folder, dict(path=path, sha256=checksum), len(value)) == value)
    return sha256(raw).hexdigest()


def compare(host, key, bundle):
    """Reauthorize both plans and compare independently before requesting a human review."""
    try:
        contract = _record(host, "contract", bundle["contract_ref"])
        gid, uid = key["goal_id"], key["unit_id"]
        _require(contract["key"] == key and re.fullmatch(r"g-[0-9a-f]{10}", gid)
                 and all(key[k] == host.scope[k] for k in ("org_id", "project_id")))
        ref = contract["plan_ref"]
        plan = host.plan(ref)
        base = host.plan(plan["source"])
        _require(digest(["plan", plan]) == ref and digest(["plan", base]) == plan["source"]
                 and plan["owner_goal"] == gid and digest(plan) == contract["plan_hash"]
                 and "inventory" not in plan and "jobs" not in base
                 and plan["index_ref"] == base["index_ref"]
                 and all(plan[k] == base[k] == v for k, v in host.scope.items()))
        if hasattr(host, "changes"):
            _require(host.changes.ref == plan["source"] and host.changes.allow_work(key, ref))
        meta = host.workbench.meta(gid)
        _require(meta["goalId"] == gid and meta["generation"] == key["revision"]
                 and meta["delegation"]["coreScope"] == host.scope
                 and meta["proposal"]["units"][0]["run"]["input"]["plan_ref"] == ref)
        units = _rebuild(host, plan, base)
        _require(uid in units)
        history = meta["delegation"]["history"]
        if uid == "index" or len(units) == 1:
            _exact(host.workbench.gdir(gid) / "files",
                   [f"work/{gid}/" + unit[0]["output"] for unit in units.values()])
        deps = []
        if uid == "index":
            for child, unit in units.items():
                if child == "index":
                    continue
                row, = (r for r in history if r["unit_id"] == child)
                sibling = dict(key, **{k: row[k] for k in ("unit_id", "attempt_id", "invocation_id")})
                _written(host, sibling, row["bundle"], ref, plan, unit, [], row)
                deps.append([f"work/{gid}/" + unit[0]["output"], unit[0]["expected_sha256"]])
        current, = (r for r in history if r["unit_id"] == uid)
        receipt = _written(host, key, bundle, ref, plan, units[uid], deps, current)
        _require(host.evaluate(key, bundle)["machine"] == "pass"
                 and host.plan(ref) == plan and host.plan(plan["source"]) == base)
        job, _, rows = units[uid]
        return dict(method="changes.python-literal-splice.v1", key=key, bundle=bundle, inputs=rows,
                    receipt_sha256=receipt, output_sha256=job["expected_sha256"])
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, OSError) as exc:
        raise Refusal("CHANGE_CHECK_UNAVAILABLE") from exc
