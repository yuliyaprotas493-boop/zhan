"""Trusted project plans. Only opaque references and candidate paths enter Workbench."""
import json
import os
import re
import stat
from hashlib import sha256
from pathlib import PurePosixPath

from batch2_protocol import Refusal, digest

CAPS = {"hash": "fn.sha256", "stats": "fn.text.stats", "replace": "fn.fs.write",
        "concat": "fn.fs.write", "index": "fn.fs.write"}
MAX_TEXT = 2 * 1024 * 1024
MAX_BINARY = 24 * 1024 * 1024


def safe_path(name):
    if (not isinstance(name, str) or not name or len(name) > 240 or "\\" in name
            or "__GOALID__" in name or any(ord(c) < 32 for c in name)
            or any(not p or p.startswith(".") or p in ("target", "node_modules", "__pycache__")
                   for p in name.split("/")) or name.endswith((".pyc", ".pyo"))):
        raise Refusal("INVALID_PATH")
    return name


def read_source(root, descriptor, limit):
    """Open beneath a pinned host directory, without following any indirect file."""
    path = safe_path(descriptor["path"])
    directory = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, directory)
    try:
        parts = path.split("/")
        for part in parts[:-1]:
            child = os.open(part, directory, dir_fd=fd)
            os.close(fd)
            fd = child
        src = os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(src, "rb") as stream:
        info = os.fstat(src)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise Refusal("INVALID_SOURCE")
        data = stream.read(limit + 1)
    if len(data) != info.st_size or sha256(data).hexdigest() != descriptor["sha256"]:
        raise Refusal("SOURCE_CHANGED")
    return data


def index_text(rows):
    return json.dumps(dict(sorted(rows)), ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def inventory_jobs(plan):
    """Expand an authorized inventory into Rust checks, without trusting proposed results."""
    files = plan["inventory"]
    if "jobs" in plan or not isinstance(files, list) or not 1 <= len(files) <= 99:
        raise Refusal("INVALID_INVENTORY")
    paths = set()
    refs = set()
    result = []
    for i, item in enumerate(files):
        path = safe_path(item["path"])
        h = item["sha256"]
        if (path in paths or not isinstance(item["ref"], str) or item["ref"] in refs
                or not re.fullmatch("[0-9a-f]{64}", h)):
            raise Refusal("INVALID_INVENTORY")
        paths.add(path)
        refs.add(item["ref"])
        result.append(dict(op="hash", sources=[item["ref"]], output=f"results/{i+1}.json",
                           expected_sha256=sha256(json.dumps(h).encode()).hexdigest()))
    return result


def sums(files):
    return "".join(f'{item["sha256"]}  {item["path"]}\n' for item in sorted(files, key=lambda f:f["path"]))


def jobs(plan):
    inventory = "inventory" in plan
    entries = inventory_jobs(plan) if inventory else plan["jobs"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 99:
        raise Refusal("INVALID_PLAN")
    result = {}
    paths = set()
    directories = set()
    for n, item in enumerate(entries):
        out = safe_path(item["output"])
        sources = item["sources"]
        op = item["op"]
        if (op not in CAPS or op == "index" or not isinstance(sources, list)
                or not 1 <= len(sources) <= (32 if op == "concat" else 1)
                or any(not isinstance(x, str) or not x.strip() for x in sources)
                or len(set(sources)) != len(sources)
                or not re.fullmatch("[0-9a-f]{64}", item["expected_sha256"])):
            raise Refusal("INVALID_JOB")
        if "alternate" in item and (op not in ("hash", "stats") or not isinstance(item["alternate"], str)
                                    or not item["alternate"].strip() or item["alternate"] in sources):
            raise Refusal("INVALID_ALTERNATE")
        path = PurePosixPath(out)
        if path in paths or path in directories or not paths.isdisjoint(path.parents):
            raise Refusal("OVERLAPPING_OUTPUT")
        paths.add(path)
        directories.update(path.parents)
        result[f"file-{n+1}"] = item
    if len(entries) > 1 or inventory:
        if not plan.get("index_ref") or any(p.parts[0] == "manifest.json" for p in paths):
            raise Refusal("MISSING_OR_CONFLICTING_INDEX")
        content = index_text((j["output"], j["expected_sha256"]) for j in entries)
        if inventory:
            content = sums(plan["inventory"])
        result["index"] = dict(op="index", output="SHA256SUMS" if inventory else "manifest.json",
                               sources=[plan["index_ref"]],
                               expected_sha256=sha256(content.encode()).hexdigest())
    return result


def run_for(plan_ref, plan_hash, gid, job):
    out = f"work/{gid}/" + job["output"]
    return dict(capabilityId=CAPS[job["op"]], input=dict(path=out, plan_ref=plan_ref, plan_hash=plan_hash),
                outputs=[out])


def proposal(plan_ref, plan, gid="__GOALID__"):
    units, people = [], {}
    plan_hash = digest(plan)
    batch = jobs(plan)
    lanes = plan.get("lanes", min(len(batch), 31))
    if type(lanes) is not int or not 1 <= lanes <= 31:
        raise Refusal("INVALID_LANES")
    for i, (uid, job) in enumerate(batch.items()):
        deps = [u["id"] for u in units] if uid == "index" else []
        pid = uid if deps else f"file-{1+i%lanes}"
        people[pid] = dict(id=pid, form="temporary_executor")
        run = run_for(plan_ref, plan_hash, gid, job)
        units.append(dict(id=uid, kind="work", capability=run["capabilityId"], purpose="项目材料处理 " + job["op"],
                          participant=pid, dependsOn=deps, produces=[job["output"]],
                          acceptance=["acceptance"], run=run))
    return dict(units=units, participants=list(people.values()), relations=[], rationale="按获准文件拆分，独审后汇总清单")


def inventory_result(plan, ticket):
    prefix = f"work/{ticket.goal_id}/"
    expected = {prefix+j["output"]: j["expected_sha256"] for j in inventory_jobs(plan)}
    if dict(ticket.inputs) != expected:
        raise Refusal("UNVERIFIED_INPUT")
    return sums(plan["inventory"])


def prepare_input(root, job, ctx, ticket, plan):
    refs = ctx["source_refs"]
    lines = ctx["text"].split("\n")
    if sorted(refs) != sorted(job["sources"]) or len(lines) != len(refs):
        raise Refusal("INCOMPLETE_INPUT")
    descriptors = dict(zip(refs, map(json.loads, lines)))
    op = job["op"]
    if op == "index":
        if list(descriptors.values()) != [{"index": True}] or not ticket.inputs:
            raise Refusal("INVALID_INDEX")
        if "inventory" in plan:
            return inventory_result(plan, ticket)
        prefix = f"work/{ticket.goal_id}/"
        return index_text((p.removeprefix(prefix), h) for p, h in ticket.inputs)
    limit = MAX_BINARY if op in ("hash", "stats") else MAX_TEXT
    parts = []
    for ref in job["sources"]:
        if "inventory" in plan:
            item = next(i for i in plan["inventory"] if i["ref"] == ref)
            if descriptors[ref] != dict(path=item["path"], sha256=item["sha256"]):
                raise Refusal("WRONG_SOURCE")
        data = read_source(root, descriptors[ref], limit)
        if op in ("hash", "stats"):
            return data
        limit -= len(data)
        parts.append(data.decode("utf-8"))
    text = "\n".join(parts)
    if op == "replace":
        old, new = job["old"], job["new"]
        if not old or text.count(old) != 1 or old == new:
            raise Refusal("AMBIGUOUS_EDIT")
        text = text.replace(old, new, 1)
    if len(text.encode()) > MAX_TEXT:
        raise Refusal("OUTPUT_TOO_LARGE")
    return text
