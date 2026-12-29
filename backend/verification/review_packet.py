"""Offline reviewer aid. Rebuild requests from local evidence, never approve or submit."""
import argparse
import json
import os
import re
import sqlite3

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .review_sources import (HEX, LEAD, Mismatch, Sources, checksum, digest, directory,
                             encode, parse, read, require)

CLAUSES = {"content": dict(text="核验指定文件及授权操作的输出摘要", constraints=[])}
COST_CLAUSES = {"content": dict(text="按预算逐月核对一次性费用、月费与退出费之和，保留超支和并列结果。", constraints=[])}
MEANING = ("I independently verified this exact inventory candidate and approve it. "
           "This does not constitute user acceptance.")
RETURN = b"zhan.return.byte-proof.v1\n"
NOTICE = "仅供复算。请核对当前请求原件后另行签署。此处不批准、不签收。"
MANUAL = ["核对用户原话、授权来源、允许的文件和操作范围", "另行确认公钥归属与审查者独立性",
          "核对原始证据、文件对应关系、遗漏及结果是否满足目标", "核对结算与交付版本，保留用户最终签收权"]


def pretty(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def stage_digest(obj):
    return checksum(json.dumps(obj, sort_keys=True, allow_nan=False).encode())


def verify(key, signature, raw):
    require(len(signature) == 64, "签名长度异常")
    try:
        key.verify(signature, raw)
    except InvalidSignature:
        raise Mismatch("签名无效") from None


def expected(s, plan, uid):
    method = "inventory.python-hashlib.v1"
    if uid != "index":
        items, name = [s.items[int(uid[5:]) - 1]], f"results/{uid[5:]}.json"
        value = encode(items[0]["sha256"])
    else:
        name, value, items, method = aggregate(s, plan.get("report"))
    inputs = [dict(ref=i["ref"], sha256=i["sha256"], size=s.sizes[i["ref"]]) for i in items]
    return name, value, inputs, method


def aggregate(s, report):
    if report == "costs":
        return "COSTS.json", s.cost_report, s.items, "costs.python-integer-window.v1"
    sums = "".join(f'{i["sha256"]}  {i["path"]}\n' for i in s.items)
    if report is None:
        return "SHA256SUMS", sums.encode(), s.items, "inventory.python-hashlib.v1"
    items = sorted(s.items, key=lambda i: (i["sha256"], i["path"]))
    duplicates = pretty(dict(filesChecked=len(items), groups=[p["paths"] for p in s.proof]))
    if report == "duplicates":
        return "DUPLICATES.json", duplicates, items, "duplicates.python-byte-comparison.v1"
    require(report == "handover", "无法识别的汇总计划")
    value = pretty({"DUPLICATES.json": duplicates.decode(), "SHA256SUMS": sums})
    return "HANDOVER.json", value, items, "handover.python-byte-comparison-and-sums.v1"


def checked_record(s, ref, output, **fields):
    # The combined report must bind the byte evidence on the first request,
    # including an empty list when every file is different.
    if output == "HANDOVER.json":
        fields["byteProof"] = s.proof
    require(encode(s.record("inventory-check", ref)) == encode(fields), "独审核对记录不符")
    return fields


def check_contract(s, meta, row, plan_ref, name, value):
    key, bundle = row["_key"], row["bundle"]
    uid, gid = key["unit_id"], key["goal_id"]
    plan = s.plans[plan_ref]
    path = f"work/{gid}/{name}"
    cap = "fn.fs.write" if uid == "index" else "fn.sha256"
    run = dict(capabilityId=cap, input=dict(path=path, plan_ref=plan_ref, plan_hash=digest(plan)), outputs=[path])
    unit, = (u for u in meta["proposal"]["units"] if u["id"] == uid)
    deps = []
    if uid == "index":
        deps = sorted([[f"work/{gid}/results/{n}.json", checksum(encode(item["sha256"]))]
                       for n, item in enumerate(s.items, 1)])
    appointment = row["lease"]["appointment"]
    ticket = appointment["ticket"]
    require(unit["run"] == run and unit["capability"] == cap and unit["produces"] == [name]
            and row["inputs"] == deps and row["capability"] == cap and row["outputs"] == [path]
            and row["run_digest"] == stage_digest(run) and row["plan_digest"] == meta["delegation"]["plan"]
            and set(ticket) == {"goal_id", "revision", "unit_id", "attempt_id", "invocation_id", "station",
                                "station_generation", "capability", "outputs", "plan_digest", "run_digest", "inputs", "group"}
            and all(row[k] == v for k, v in ticket.items()) and appointment["member_id"] == row["member_id"]
            and appointment["appointment_id"] == row["appointment_id"]
            and row["lease_id"] == row["lease"]["lease_id"] == digest([key, row["appointment_id"]]),
            "执行任命或计划版本不符")
    materials = [plan["index_ref"] if uid == "index" else s.items[int(uid[5:]) - 1]["ref"]]
    job = dict(op="index" if uid == "index" else "hash", sources=materials, output=name,
               expected_sha256=checksum(value))
    contract = dict(capability=cap, key=key, scope={k: key[k] for k in ("org_id", "project_id", "goal_id", "revision")},
                    plan_ref=plan_ref, plan_hash=digest(plan), plan_digest=row["plan_digest"],
                    run_digest=row["run_digest"], strategy="project." + digest([s.scope, job]),
                    clauses=COST_CLAUSES if uid == "index" and plan.get("report") == "costs" else CLAUSES,
                    checks={"content": ["sha256"]}, review_required=True, policy_version=1,
                    outputs=[path], materials=materials, operation=job["op"], expected_sha256=checksum(value),
                    dependencies=deps, experience=None, can_correct=False, corrected=False, rework_of=None,
                    max_chars=32768)
    require(encode(s.record("contract", bundle["contract_ref"])) == encode(contract), "合同内容不符")
    return contract


def check_tree(root, allowed):
    branches = {}
    for name in allowed:
        part, _, tail = name.partition("/")
        if tail:
            branches.setdefault(part, []).append(tail)
        else:
            branches[part] = []
    require({p.name for p in directory(root).iterdir()} == set(branches), "候选或交付文件集合不符")
    for name, children in branches.items():
        if children:
            check_tree(root / name, children)


def check_bytes(s, meta, row, contract, value):
    key, b = row["_key"], row["bundle"]
    gid, uid, iid = key["goal_id"], key["unit_id"], key["invocation_id"]
    path, = contract["outputs"]
    folder = s.w / "private/units" / digest(key)
    candidate = folder / "candidate"
    check_tree(candidate, [path])
    require(read(candidate / path) == value == read(s.w / "goals" / gid / "files" / path), "候选与逐字节复算不符")
    manifest = {path: checksum(value)}
    require(s.record("manifest", b["manifest_ref"]) == manifest and b["artifact_digest"] == digest(manifest))
    raw = read(folder / "runtime/receipts" / (iid + ".json"))
    receipt = parse(raw)
    output = dict(path=path, bytes=len(value)) if uid == "index" else parse(value)
    require(receipt["contract"] == "gen-runtime/1" and receipt["status"] == "succeeded"
            and receipt["capabilityId"] == contract["capability"] and receipt["invocationId"] == iid
            and receipt["workspace"] == str(candidate) and encode(receipt["output"]) == encode(output),
            "原始执行回执不符")
    fact, = row["_evidence"]
    require(fact == dict(kind="task_receipt", ref=f"stage-e://{gid}/runtime/receipts/{iid}", sha256=checksum(raw)),
            "履历回执不符")
    arts = [dict(path=path, bytes=len(value), sha256=checksum(value))]
    receiver = row["receiver"]
    result = meta["receipts"][uid]
    require(receiver["artifacts"] == arts and receiver["artifact_digest"] == row["artifact_digest"] == stage_digest(arts)
            and all(receiver[k] == receipt[k] for k in ("capabilityId", "invocationId", "status", "tier", "sandbox"))
            and all(result[k] == v for k, v in receiver.items()) and result["performedBy"] == row["member_id"]
            and result["unitId"] == uid and result["lease_id"] == row["lease_id"], "交付回执不符")
    cand = s.record("candidate", b["candidate_ref"])
    require(cand == dict(contract_ref=b["contract_ref"], artifact_digest=digest(manifest),
                         manifest_ref=b["manifest_ref"], key=key, deleted=[], matched=True,
                         receipt_ref=cand["receipt_ref"]))
    proof = s.record("receipt", cand["receipt_ref"])
    usage = [dict(pool_id="execution", amount=1, unit="steps")]
    provider = "local-" + digest(key)
    require(HEX.fullmatch(proof["request_hash"]) and proof["kind"] == "receipt" and proof["key"] == key and proof["provider_id"] == provider and proof["usage"] == usage
            and proof["raw"] == dict(invocation_id=iid, provider_id=provider, receipt_sha256=checksum(raw),
                                    state="succeeded", usage=usage), "候选回执不符")
    tool, = b["evidence_refs"]
    require(s.record("tool", tool) == dict(candidate_ref=b["candidate_ref"], clause_id="content",
                                           contract_ref=b["contract_ref"], kind="sha256", passed=True))
    return checksum(raw)


def check_versions(s, folder, keys, public, requests, proof):
    """Classify valid detached signatures separately from which bytes are current."""
    result = []
    for rid, request, current, wave in requests:
        original = dict(request)
        if "supplement" in original:
            require(proof is not None and isinstance(original["supplement"], dict), "补证超出范围")
        extra = original.pop("supplement", None)
        parent = checksum(pretty(original))
        payload = pretty(request)
        accepted = folder / (rid + ".sig")
        returned = folder / (rid + ".return.sig")
        pinned = s.w / "private" / ("returned-" + rid + ".json")
        signed, sent_back = os.path.lexists(accepted), os.path.lexists(returned) or os.path.lexists(pinned)
        require(not (signed and sent_back), "退回与签署冲突")
        if signed:
            signature = read(accepted, 64)
            verify(public, signature, payload)
            keys.add((rid, signature.hex()))
        if sent_back:
            require(proof is not None and extra is None, "退回超出补证范围")
            saved = bytes.fromhex(parse(read(pinned, 256))) if os.path.lexists(pinned) else None
            signature = read(returned, 64) if os.path.lexists(returned) else saved
            require(saved is None or saved == signature)
            verify(public, signature, RETURN + payload)
        if extra is not None:
            require(proof is not None and any(r[0] == parent for r in requests), "补证缺少原请求")
            saved = parse(read(s.w / "private" / ("returned-" + parent + ".json"), 256))
            verify(public, bytes.fromhex(saved), RETURN + pretty(original))
            require(encode(extra) == encode(dict(groups=proof, parent=parent, reason="byte-proof",
                                                returnSignature=saved, round=1)), "逐组补证不符")
            wave = "补证"
        result.append(dict(request=rid, wave=wave, current=current and not sent_back,
                           signature="已退回" if sent_back else "现有签名有效" if signed else "未签署"))
    require(sum(v["current"] for v in result) <= 1)
    return sorted(result, key=lambda r: (r["current"], r["request"]))


def check_unit(s, meta, row, people, plan_ref, pending, requests, folder, public):
    key, uid = row["_key"], row["unit_id"]
    require(requests and row["phase"] in ("reviewed", "awaiting_review") and row["settled"] is True
            and all(row[k] == key[k] for k in ("attempt_id", "revision", "goal_id"))
            and (uid in pending) == (row["phase"] == "awaiting_review"), "单元状态或请求缺失")
    plan = s.plans[plan_ref]
    name, value, inputs, method = expected(s, plan, uid)
    contract = check_contract(s, meta, row, plan_ref, name, value)
    raw_hash = check_bytes(s, meta, row, contract, value)
    trust = s.authority["reviewer"]
    reviewer = {k: trust[k] for k in ("member", "instance", "family")}
    versions, signed = [], set()
    require(set(row["bundle"]) == {"history_ref", "evidence_refs", "manifest_ref", "candidate_ref",
                                  "contract_ref", "artifact_digest"})
    before = s.record("member_history", row["bundle"]["history_ref"])
    require(before["scope"] == contract["scope"] and before["coverage"] == "registered_leases"
            and before["legacy"] is False and any(p["runtime_id"] == key["invocation_id"]
                                                for p in before["participants"]))
    for rid, request in requests:
        b = request["check"]["bundle"]
        require(b == dict(row["bundle"], history_ref=b["history_ref"]))
        history = s.record("member_history", b["history_ref"])
        current = history["participants"] == people
        require(current or (uid != "index" and len(people) == len(s.items) + 1
                            and history["participants"] == people[:-1]), "请求中的参与历史不符")
        require(history == dict(coverage="registered_leases", legacy=False, scope=contract["scope"],
                                participants=history["participants"]))
        check = checked_record(s, request["check_ref"], name, key=key, bundle=b, inputs=inputs, method=method,
                               receipt_sha256=raw_hash, output_sha256=checksum(value))
        expected_req = dict(protocol="zhan.inventory.approval.v1", scope=s.scope, signing_means=MEANING,
                            public_key=trust["public_key"], reviewer=reviewer, check_ref=request["check_ref"],
                            check=check, clauses=contract["clauses"], plan_ref=plan_ref, output=contract["outputs"])
        if "supplement" in request:
            expected_req["supplement"] = request["supplement"]
        require(pretty(expected_req) == pretty(request), "原始独审请求不符")
        wave = "汇总" if uid == "index" else "历史更新" if len(history["participants"]) > len(s.items) else "文件初审"
        versions.append((rid, request, current, wave))
    proof = s.proof if name == "DUPLICATES.json" else None
    states = check_versions(s, folder, signed, public, versions, proof)
    if uid in pending:
        require(pending[uid] == key["invocation_id"] and any(r[2] for r in versions), "缺少当前波次的请求")
    else:
        verified = row["verification"]
        review = s.record("review", verified["review_ref"])
        rid, request, current, _ = next(v for v in versions if v[1]["check_ref"] == review["check_ref"]
                                      and (v[0], review["signature"]) in signed)
        clause_hash = checksum(json.dumps(contract["clauses"]["content"], sort_keys=True, ensure_ascii=False).encode())
        require(review["substitute"] is False and review["covered"] == ["content"]
                and review["reviewed_deleted"] == [] and review["clause_hashes"] == {"content": clause_hash}
                and row["review"] == dict(invocation_id=key["invocation_id"], reviewer_id=reviewer["member"],
                                          approved=True, artifact_digest=row["artifact_digest"])
                and verified["history_ref"] == request["check"]["bundle"]["history_ref"] == review["history_ref"]
                and review["reviewer"] == reviewer and review["candidate_ref"] == row["bundle"]["candidate_ref"]
                and review["contract_ref"] == row["bundle"]["contract_ref"] and review["verdict"] == "pass"
                and (meta["status"] != "completed" or current), "已有签名与当前证据不符")
    if not any(v["current"] for v in states):
        remaining = "退回后等待补证" if uid == "index" else "等待更新参与历史后重新独审"
    elif any(v["current"] and v["signature"] == "未签署" for v in states):
        remaining = "待人工判断并独立签署"
    else:
        remaining = "待宿主核对签名" if uid in pending else "已有签名，仍须核对交付"
    return dict(unit=uid, output=name, sha256=checksum(value), receipt=raw_hash,
                inputs=inputs, versions=states, member=row["member_id"], remaining=remaining)


def check_goal(s, gid, requests, folder, public):
    filename = s.w / "goals" / gid / "meta.json"
    raw = read(filename, 32 * 1024 * 1024)
    meta = parse(raw)
    data = meta["delegation"]
    require(meta["goalId"] == gid and data["coreScope"] == s.scope and meta["paused"] is False
            and meta["status"] in ("awaiting_review", "completed") and meta["kernelPlan"]["verdict"] == "admitted"
            and meta["kernelPlan"]["structureDigest"] == data["plan"] and not meta["modelCalls"], "目标不在可复核状态")
    plan_ref = meta["proposal"]["units"][0]["run"]["input"]["plan_ref"]
    require(plan_ref in s.plans, "计划未经授权")
    original = s.original(gid, meta, plan_ref)
    rows = {r["unit_id"]: r for r in data["history"]}
    files = [f"file-{i+1}" for i in range(len(s.items))]
    pending = data["pending"]
    require([u["id"] for u in meta["proposal"]["units"]] == files + ["index"]
            and len(rows) == len(data["history"]) and set(files) <= set(rows) <= {*files, "index"}
            and set(rows) == set(requests) == set(meta["receipts"]) and set(pending) <= set(rows)
            and bool(pending) == (meta["status"] == "awaiting_review")
            and (pending or "index" in rows), "独审请求或汇总不完整")
    if s.costs:
        # The summary may not yet have a receipt. Check its planned inputs and output anyway.
        index = meta["proposal"]["units"][-1]
        path = f"work/{gid}/COSTS.json"
        run = dict(capabilityId="fn.fs.write", outputs=[path],
                   input=dict(path=path, plan_ref=plan_ref, plan_hash=digest(s.plans[plan_ref])))
        require(index["dependsOn"] == files and index["produces"] == ["COSTS.json"]
                and index["capability"] == "fn.fs.write" and index["run"] == run, "报价汇总计划不符")
    people = s.participants(gid, rows, plan_ref)
    trust = s.authority["reviewer"]
    require(trust["family"].lower() != "rust" and trust["member"] != LEAD
            and all(trust["member"] != p["member_id"] and trust["instance"] != p["runtime_id"] for p in people),
            "审查人与执行方重合")
    units = [check_unit(s, meta, rows[uid], people, plan_ref, pending, requests[uid], folder, public)
             for uid in files + (["index"] if "index" in rows else [])]
    check_tree(filename.parent / "files", [f'work/{gid}/{unit["output"]}' for unit in units])
    require(read(filename, 32 * 1024 * 1024) == raw, "核对时目标已发生变化")
    numbers = {item["path"]: n for n, item in enumerate(s.items, 1)}
    report = {None: "清单", "duplicates": "查重", "handover": "交接核对",
              "costs": "方案成本比较"}[s.plans[plan_ref].get("report")]
    groups = [[numbers[p] for p in group["paths"]] for group in s.proof] if plan_ref != s.base else []
    return dict(goal=gid, original=original, plan=plan_ref, units=units, matchingFileNumbers=groups,
                report=report, paraphrased=meta["text"] != s.plans[plan_ref]["objective"],
                summary="已复算" if "index" in rows else "尚未生成")


def packet(workspace, project, organization=None):
    return _packet(Sources(workspace, project, organization))


def _packet(s):
    trust = s.authority["reviewer"]
    require(set(trust) == {"member", "instance", "family", "public_key"} and HEX.fullmatch(trust["public_key"])
            and all(isinstance(v, str) and v.strip() for v in trust.values()), "审查员身份无效")
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(trust["public_key"]))
    folder = directory(s.w / "private/review-requests", private=True)
    requests = {}
    paths = sorted(folder.iterdir())
    require(0 < len(paths) <= 2500, "请核对独审目录")
    for path in paths:
        if path.suffix == ".sig":
            require(re.fullmatch(r"[0-9a-f]{64}(?:\.return)?\.sig", path.name)
                    and (folder / (path.name[:64] + ".json")).is_file(), "签名缺少关联请求")
            continue
        require(path.suffix == ".json" and HEX.fullmatch(path.stem), "无法识别的独审文件")
        raw = read(path, 256 * 1024)
        request = parse(raw)
        require(checksum(raw) == path.stem and raw == pretty(request), "请求原件已变更")
        require(request["plan_ref"] in (s.claims or s.plans), "独审请求未关联已认领的授权")
        key = request["check"]["key"]
        requests.setdefault(key["goal_id"], {}).setdefault(key["unit_id"], []).append((path.stem, request))
    goals = sorted(p.name for p in directory(s.w / "goals").iterdir() if re.fullmatch("g-[a-f0-9]{10}", p.name))
    require(goals and goals == sorted(requests), "目标和请求不对应")
    registered = s.registrations()
    s.recompute()
    result = [check_goal(s, gid, requests[gid], folder, public) for gid in goals]
    s.live()
    require(parse(read(s.w / "order.json", 128)) == s.base and parse(read(s.w / "authority.json", 4096)) == s.authority
            and s.read_claims() == s.claims and s.registrations() == registered
            and sorted(folder.iterdir()) == paths, "核对期间授权或请求发生变化")
    return dict(recomputed=True, rehearsal=s.authority["rehearsal"], goals=result, manualChecks=MANUAL,
                reviewerFingerprint=checksum(bytes.fromhex(trust["public_key"])), notice=NOTICE)


def display(result):
    print(("演练" if result["rehearsal"] else "本地") + " · 审查公钥摘要 " + result["reviewerFingerprint"])
    for goal in result["goals"]:
        print(f'{goal["goal"]} · {goal["report"]} · 汇总{goal["summary"]}')
        if goal["paraphrased"]:
            print("用户原话与授权标题不同，需人工核对语义。")
        if goal["report"] in ("查重", "交接核对"):
            print("同内容文件序号组", goal["matchingFileNumbers"] or "无")
        for unit in goal["units"]:
            if unit["unit"] != "index":
                source = unit["inputs"][0]
                print(f'  文件 {unit["unit"][5:]} · {source["size"]} 字节 · 来源 {source["sha256"][:12]}')
            print(f'  {unit["output"]} · 输出 {unit["sha256"][:12]} · 回执 {unit["receipt"][:12]}')
            print("    " + unit["remaining"])
            for item in unit["versions"]:
                status = "当前" if item["current"] else "旧请求，勿签"
                print(f'    {item["request"]}.json  {item["wave"]} / {status} / {item["signature"]}')
    print("仍需人工核对")
    for item in result["manualChecks"]:
        print("  · " + item)
    print(NOTICE)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读复算本地清单、查重、交接核对或方案成本比较的独审请求。请先停止工作区写入。")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--organization")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = packet(args.workspace, args.project, args.organization)
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, IndexError, KeyError,
            OverflowError, RecursionError, StopIteration, RuntimeError) as exc:
        message = str(exc) if isinstance(exc, Mismatch) else "证据缺失、格式不符或路径不可用"
        print(json.dumps(dict(recomputed=False, error=message), ensure_ascii=False) if args.json else "停止核对 · " + message)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        display(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
