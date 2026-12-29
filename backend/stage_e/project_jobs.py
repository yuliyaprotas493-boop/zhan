"""Trusted project plans. Only opaque references and candidate paths enter Workbench."""
import json
import re
from hashlib import sha256
from pathlib import PurePosixPath

from batch2_protocol import Refusal, digest
from .project_sources import MAX_BINARY, MAX_TEXT, read_source, safe_path

CAPS = {"hash": "fn.sha256", "stats": "fn.text.stats", "replace": "fn.fs.write",
        "concat": "fn.fs.write", "index": "fn.fs.write"}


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


def duplicate_groups(items):
    by_hash = {}
    for item in items:
        by_hash.setdefault(item["sha256"], []).append(item["path"])
    return sorted(sorted(paths) for paths in by_hash.values() if len(paths) > 1)


def inventory_output(plan):
    items = plan["inventory"]
    if plan.get("report") == "costs":
        from .costs import render
        return "COSTS.json", render(plan["costBasis"])
    if plan.get("report") in ("duplicates", "handover"):
        result = dict(groups=duplicate_groups(items), filesChecked=len(items))
        text = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        if plan["report"] == "handover":
            files = {"DUPLICATES.json": text, "SHA256SUMS": sums(items)}
            return "HANDOVER.json", json.dumps(files, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        return "DUPLICATES.json", text
    if "report" in plan:
        raise Refusal("UNKNOWN_INVENTORY_REPORT")
    return "SHA256SUMS", sums(items)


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
        if inventory:
            output, content = inventory_output(plan)
        else:
            output = "manifest.json"
            content = index_text((j["output"], j["expected_sha256"]) for j in entries)
        result["index"] = dict(op="index", output=output,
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
        purpose = ("逐月核对方案总成本" if job["op"] == "index" and plan.get("report") == "costs"
                   else "项目材料处理 " + job["op"])
        units.append(dict(id=uid, kind="work", capability=run["capabilityId"], purpose=purpose,
                          participant=pid, dependsOn=deps, produces=[job["output"]],
                          acceptance=["acceptance"], run=run))
    reason = ("逐份核验预算和报价，独审后比较使用期限内的总成本" if plan.get("report") == "costs"
              else "按获准文件拆分，独审后汇总清单")
    if "trial" in plan and "source" in plan:
        reason = "按已独立试验的改动分别生成副本，复核每份修改与回退依据"
        for unit in units:
            unit["purpose"] = "核对变更清单" if unit["id"] == "index" else "写入隔离副本"
    return dict(units=units, participants=list(people.values()), relations=[], rationale=reason)


def inventory_result(plan, ticket):
    prefix = f"work/{ticket.goal_id}/"
    expected = {prefix+j["output"]: j["expected_sha256"] for j in inventory_jobs(plan)}
    if dict(ticket.inputs) != expected:
        raise Refusal("UNVERIFIED_INPUT")
    return inventory_output(plan)[1]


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
