"""Verify the disclosed rehearsal evidence without importing or launching the product."""
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HERE = Path(__file__).resolve().parent
FINGERPRINT = "80d2c968ec5a3aa341a5d7ba147a827dd9cd49b924a163f45b8dd683ecf08d8f"
RETRY_FINGERPRINT = "287cdb49ef89d0e6c2393197d5c0b5a69da2a441e2162d9e0991e89653007020"
OBJECTIVES = dict(handover="交接前查重并生成校验清单", inventory="生成项目文件校验清单",
                  duplicates="查找内容相同的文件", costs="按预算比较方案总成本")
FILENAMES = dict(handover="HANDOVER.json", inventory="SHA256SUMS", duplicates="DUPLICATES.json", costs="COSTS.json")
SINGLES = {
    "inventory": "c17ca22e0aebc6f7853d281471a33563e44090af5cfe049def0063f73985493e",
    "duplicates": "9177f80f24ee69b3e1408bb3a2236e0c7dd272e6efe258c995fd5b8b1aff444d",
    "costs": "9b875c286d1a64b990e8c1e3730734ea4f7fbb9968c8af5a3665319c717c272f",
}


def sha(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def pretty(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def quotes(sources):
    """Calculate all four example quotes over ten months, including ties and an empty feasible set."""
    budget = json.loads(sources["预算.json"])
    check(budget == {"最短月数": 1, "最长月数": 10, "总预算元": "50.00"}, "预算不符")
    options = []
    for path, doc in sorted(sources.items()):
        if path == "预算.json":
            continue
        item = json.loads(doc)
        amounts = [Decimal(item[k]) * 100 for k in ("一次性元", "每月元", "退出元")]
        check(all(int(n) == n for n in amounts), "金额精度不符")
        upfront, monthly, exit_fee = map(int, amounts)
        options.append(dict(name=item["方案"], source=item["依据"], upfrontFen=upfront,
                            monthlyFen=monthly, exitFen=exit_fee))
    months = range(1, 11)
    basis = dict(minMonths=1, maxMonths=10, budgetFen=5000, options=options)
    totals = {o["name"]: {m: o["upfrontFen"] + o["exitFen"] + m * o["monthlyFen"] for m in months}
              for o in options}
    details = []
    for item in options:
        amounts = totals[item["name"]]
        end = max((m for m, n in amounts.items() if n <= 5000), default=None)
        details.append(dict(item, firstFen=amounts[1], lastFen=amounts[10], withinThrough=end))

    def best(m):
        low = min(row[m] for row in totals.values())
        return sorted(k for k, row in totals.items() if row[m] == low <= 5000)

    bands = []
    for winners, group in groupby(months, key=best):
        run = list(group)
        bands.append({"from": run[0], "through": run[-1], "best": winners})
    check([(b["through"], b["best"]) for b in bands] ==
          [(3, ["租架"]), (4, ["租架", "购架"]), (8, ["购架"]), (10, [])], "预算分段不符")
    return basis, pretty(dict(basis, options=details, schema="zhan.cost-comparison.v1", currency="CNY", bands=bands))


def outputs(sources, kind="handover"):
    if kind == "costs":
        return quotes(sources)[1]
    by_bytes = defaultdict(list)
    for name, raw in sorted(sources.items()):
        by_bytes[raw].append(name)
    groups = sorted(names for names in by_bytes.values() if len(names) > 1)
    check(len(sources) == 5 and groups == [["展架/上层.txt", "展架/备忘/预留格.txt"]], "样本不符")
    check(len(sources["展架/中层.txt"]) == len(sources["展架/上层.txt"]), "等长对照缺失")
    sums = "".join(f"{sha(raw)}  {name}\n" for name, raw in sorted(sources.items()))
    duplicates = pretty(dict(filesChecked=len(sources), groups=groups)).decode()
    parts = {"DUPLICATES.json": duplicates, "SHA256SUMS": sums}
    return pretty(parts) if kind == "handover" else parts[FILENAMES[kind]].encode()


def bindings(first, inputs, by_unit, kind, sources):
    """Rebuild this rehearsal's four-worker plan and both participation records."""
    workers = [f"mem_local_inventory_{i}" for i in range(4)]
    inventory = [dict(path=p, ref=t["ref"], sha256=t["sha256"]) for p, t in inputs.items()]
    index = sha(canonical(["source", dict(text='{"index": true}')]))
    plan = dict(**first["scope"], objective=OBJECTIVES[kind], policy_version=1,
                lanes=4, worker_ids=workers, inventory=inventory, index_ref=index)
    if kind == "inventory":
        base = plan.copy()
        for alt in ("duplicates", "handover"):
            derived = dict(base, objective=OBJECTIVES[alt], report=alt)
            plan[alt + "_ref"] = sha(canonical(["plan", derived]))
    else:
        plan["report"] = kind
        if kind == "costs":
            plan["costBasis"] = quotes(sources)[0]
    check(sha(canonical(["plan", plan])) == first["plan_ref"], "授权计划不符")
    key = first["check"]["key"]
    scope = {k: key[k] for k in ("org_id", "project_id", "goal_id", "revision")}
    people = []
    result = []
    for uid in sorted(by_unit):
        member = "mem_local_inventory_lead" if uid == "index" else workers[(int(uid[5:]) - 1) % 4]
        iid = by_unit[uid]["invocation"]
        source = f"stage-e://{scope['goal_id']}/runtime/receipts/{iid}"
        people.append(dict(member_id=member, runtime_id=iid, evidence_ref=source, model_family="rust"))
        if len(people) in (5, 6):
            history = dict(scope=scope, legacy=False, coverage="registered_leases", participants=people)
            result.append(sha(canonical(["member_history", history])))
    return result


def verify(path, fingerprint, kind="handover"):
    raw = path.read_bytes()
    data = json.loads(raw)
    check(raw == pretty(data), "留档格式变更或含重复键")
    check(data["objective"] == OBJECTIVES[kind] and data["accepted"] is False, "演练目标或签收标记不符")
    sources = {name: value.encode() for name, value in data["sources"].items()}
    report = outputs(sources, kind)
    check(report == data["handover" if kind == "handover" else "report"].encode(), "候选汇总不符")
    inputs = {}
    for name, raw in sorted(sources.items()):
        description = json.dumps(dict(path=name, sha256=sha(raw)), sort_keys=True)
        ref = sha(canonical(["source", dict(text=description)]))
        inputs[name] = dict(ref=ref, size=len(raw), sha256=sha(raw))
    led = data["settlement"]
    check(led["steps"] == led["settled"] == len(led["entries"]) == 6, "结算笔数不符")
    check(led["tokens"] == led["unknown"] == led["conflicts"] == 0, "计量异常")
    by_unit = {entry["unit"]: entry for entry in led["entries"]}
    check(len(by_unit) == len({e["invocation"] for e in by_unit.values()}) == 6, "重复结算")
    rows = data["requests"]
    key = bytes.fromhex(rows[0]["request"]["public_key"])
    check(sha(key) == fingerprint, "独审公钥不符")
    public = Ed25519PublicKey.from_public_bytes(key)
    reviewer = dict(family="zhan.local.recompute.v1." + kind,
                    instance="review-" + fingerprint[:32], member="mem_independent_r24")
    signed, histories, scope = {}, defaultdict(set), set()
    seen = set()
    before, after = bindings(rows[0]["request"], inputs, by_unit, kind, sources)
    waves = data["waves"]
    first = set(waves[0]["requested"])
    for row in rows:
        req = row["request"]
        raw = pretty(req)
        rid = sha(raw)
        check(rid not in seen, "请求重复")
        seen.add(rid)
        check(req["public_key"] == key.hex() and req["reviewer"] == reviewer, "签署身份不符")
        check(req["protocol"] == "zhan.inventory.approval.v1" and "supplement" not in req, "非授权协议")
        body = req["check"]
        check(req["check_ref"] == sha(canonical(["inventory-check", body])), "复算记录摘要不符")
        k = body["key"]
        gid, uid = k["goal_id"], k["unit_id"]
        scope.add((gid, req["plan_ref"], canonical(req["scope"])))
        check(k["revision"] == 1 and all(k[field] == req["scope"][field] for field in ("org_id", "project_id")),
              "项目范围不符")
        check(by_unit[uid] == dict(goal=gid, unit=uid, invocation=k["invocation_id"],
                                  receipt=body["receipt_sha256"], steps=1), "回执与结算摘录不符")
        if uid == "index":
            output, filename = report, FILENAMES[kind]
            expected = list(inputs.values())
            if kind in ("handover", "duplicates"):
                expected = [inputs[p] for p in sorted(inputs, key=lambda p: (inputs[p]["sha256"], p))]
            if kind == "handover":
                group, = json.loads(json.loads(report)["DUPLICATES.json"])["groups"]
                proof = [dict(paths=group, bytesPerFile=len(sources[group[0]]), identical=True)]
                check(body["byteProof"] == proof, "逐字节核对依据不符")
        else:
            n = int(uid.removeprefix("file-"))
            expected = [inputs[sorted(inputs)[n - 1]]]
            output, filename = canonical(expected[0]["sha256"]), f"results/{n}.json"
        check(body["inputs"] == expected and body["output_sha256"] == sha(output), "输入或输出不符")
        check(req["output"] == [f"work/{gid}/{filename}"], "产物路径不符")
        history = body["bundle"]["history_ref"]
        check(history == (before if rid in first else after), "参与履历不符")
        histories[history].add(uid)
        if not row["signature"]:
            check(fingerprint == FINGERPRINT and uid == "index", "应有签名缺失")
        else:
            public.verify(bytes.fromhex(row["signature"]), raw)
            signed[rid] = uid
    check(len(scope) == 1, "超出单笔订单范围")
    files = {f"file-{i}" for i in range(1, 6)}
    check(sorted(signed) == sorted(r for w in waves for r in w["requested"]), "签署批次不符")
    check(len(first) == 5 and {signed[rid] for rid in first} == files, "初审批次不符")
    if fingerprint == FINGERPRINT:
        check(len(waves) == 1 and waves[0]["checkedAt"] <= data["stopped"], "停止记录不符")
        check(data["status"] == "awaiting_review" and data["pending"] == ["index"], "终态不符")
        check(len(rows) == 6 and len(signed) == 5, "首单签署范围不符")
        check(histories == {before: files, after: {"index"}}, "首单历史不符")
        print(path.name, gid, "五份初审签名有效，汇总未签。")
    else:
        check(len(rows) == len(signed) == 11 and len(waves) == 3, "重测签署范围不符")
        check([len(w["requested"]) for w in waves] == [5, 1, 5], "批次数量不符")
        check(signed[waves[1]["requested"][0]] == "index", "缺少汇总签名")
        check(histories == {before: files, after: files | {"index"}}, "重核历史不符")
        check(all(a["checkedAt"] <= b["checkedAt"] for a, b in zip(waves, waves[1:])), "批次时间错序")
        v = data["verification"]
        check(data["status"] == "completed" and not data["pending"] and v["verdict"] == "PASS"
              and all(v[k] is True for k in ("automaticDeliveryCheck", "integrity_passed", "task_passed")),
              "交付状态摘录不符")
        print(path.name, gid, "五份初审、一份汇总、五份重核签名有效。")
    return report, seen


if __name__ == "__main__":
    prior, old = verify(HERE / "stopped.json", FINGERPRINT)
    current, new = verify(HERE / "completed.json", RETRY_FINGERPRINT)
    check(prior == current and old.isdisjoint(new), "两单结果不同或请求复用")
    print("两单汇总逐字节一致，SHA-256", sha(current))
    known = old | new
    for kind, fingerprint in SINGLES.items():
        report, ids = verify(HERE / (kind + ".json"), fingerprint, kind)
        check(known.isdisjoint(ids), "请求复用")
        known.update(ids)
        if kind != "costs":
            check(report == json.loads(current)[FILENAMES[kind]].encode(), "单项结果与合单不符")
