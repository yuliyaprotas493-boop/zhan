"""Verify this disclosed three-file trial without launching the workbench."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

FINGERPRINT = "cfb03c1b9572b051b99ae253d378ebc54469952f6544b604fc1b05d29857bd5b"
QUESTION = "这三份文件里有没有内容一模一样的？给我指出来就行，别删。"


def check(valid, reason):
    if not valid:
        raise ValueError(reason)


def sha(raw):
    return sha256(raw).hexdigest()


def encode(value, *, ascii_only=False):
    return json.dumps(value, sort_keys=True, ensure_ascii=ascii_only, separators=(",", ":")).encode()


def pretty(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def ref(kind, value):
    return sha(encode([kind, value]))


def inputs_for(sources):
    groups = defaultdict(list)
    inventory = []
    for path, raw in sorted(sources.items()):
        groups[raw].append(path)
        doc = dict(path=path, sha256=sha(raw))
        inventory.append(dict(doc, ref=ref("source", dict(text=json.dumps(doc, sort_keys=True)))))
    matches = [paths for paths in groups.values() if len(paths) > 1]
    check(matches == [["石桥.txt", "观察簿.txt"]] and sorted(sources) == ["河岸.txt", *matches[0]]
          and {len(value) for value in sources.values()} == {38}, "样本或分组不符")
    return inventory, pretty(dict(filesChecked=3, groups=matches))


def verify(path):
    raw = path.read_bytes()
    data = json.loads(raw)
    check(raw == pretty(data) and data["text"] == QUESTION, "格式或原话不符")
    documents = {p: s.encode() for p, s in data["sources"].items()}
    inventory, expected = inputs_for(documents)
    check(data["report"].encode() == expected, "查重报告不符")
    check(data["downloads"] == [dict(width=w, bytes=len(expected), sha256=sha(expected))
                                for w in (390, 1366)], "下载摘录不符")

    common = data["common"]
    key = bytes.fromhex(common["public_key"])
    check(sha(key) == FINGERPRINT and common["reviewer"] == dict(member="mem_independent_r26",
          family="zhan.local.recompute.v1.questions", instance="review-" + FINGERPRINT[:32]), "公钥或身份不符")
    public = Ed25519PublicKey.from_public_bytes(key)
    scope = common["scope"]
    workers = [f"mem_local_inventory_{n}" for n in range(data["lanes"])]
    check(1 <= len(workers) <= 3, "文件核验分工不符")
    plan = dict(**scope, objective="查找内容相同的文件", report="duplicates", inventory=inventory,
                lanes=len(workers), worker_ids=workers, policy_version=1,
                index_ref=ref("source", dict(text='{"index": true}')))
    plan_ref = ref("plan", plan)
    check(common["plan_ref"] == plan_ref and common["protocol"] == "zhan.inventory.approval.v1",
          "签署计划或协议不符")
    proposed = data["registration"]["proposal"]
    body = dict(requestId=data["registration"]["id"], text=QUESTION, proposal=proposed)
    check(sha(encode(body, ascii_only=True)) == data["registration"]["digest"], "原话与提案登记不符")
    files = ["file-1", "file-2", "file-3"]
    names = files + ["index"]
    outputs = dict(zip(names, ["results/1.json", "results/2.json", "results/3.json", "DUPLICATES.json"]))
    check([u["id"] for u in proposed["units"]] == names, "提案步骤不符")
    for uid, u in zip(names, proposed["units"]):
        out = f"work/__GOALID__/{outputs[uid]}"
        cap = "fn.fs.write" if uid == "index" else "fn.sha256"
        run = dict(capabilityId=cap, outputs=[out], input=dict(path=out, plan_ref=plan_ref, plan_hash=sha(encode(plan))))
        check(u["run"] == run and u["capability"] == cap and u["produces"] == [outputs[uid]]
              and u["dependsOn"] == (files if uid == "index" else []), "派工内容不符")

    ledger = data["settlement"]
    entries = {e["unit"]: e for e in ledger["entries"]}
    check(ledger["settled"] == ledger["steps"] == len(ledger["entries"]) == 4 and set(entries) == set(names)
          and len({e["invocation"] for e in entries.values()}) == 4
          and ledger["tokens"] == ledger["unknown"] == ledger["conflicts"] == 0, "结算不符")
    gid = entries["index"]["goal"]
    who = dict(org_id=scope["org_id"], project_id=scope["project_id"], goal_id=gid, revision=1)
    people = []
    for i, uid in enumerate(names):
        iid = entries[uid]["invocation"]
        member = "mem_local_inventory_lead" if uid == "index" else workers[i % len(workers)]
        people.append(dict(member_id=member, model_family="rust", runtime_id=iid,
                           evidence_ref=f"stage-e://{gid}/runtime/receipts/{iid}"))

    inputs = [dict(ref=d["ref"], sha256=d["sha256"], size=len(documents[d["path"]])) for d in inventory]
    waves = data["waves"]
    check(len(waves) == 3 and len(data["signed"]) == 7, "签署数量不符")
    seen = set()
    for wave, batch in enumerate(waves):
        history = ref("member_history", dict(scope=who, legacy=False, coverage="registered_leases",
                                              participants=people[:3] if wave == 0 else people))
        reviewed = []
        check(batch["registered"] == data["registration"]["digest"], "签前登记不符")
        for rid in batch["requested"]:
            row = data["signed"][rid]
            req = dict(**common, **row["fields"])
            raw = pretty(req)
            check(sha(raw) == rid and rid not in seen and "supplement" not in req, "请求有误或重复")
            seen.add(rid)
            public.verify(bytes.fromhex(row["signature"]), raw)
            proof = req["check"]
            uid = proof["key"]["unit_id"]
            reviewed.append(uid)
            check(req["check_ref"] == ref("inventory-check", proof) and proof["bundle"]["history_ref"] == history
                  and all(proof["key"][k] == v for k, v in who.items()), "复算、履历或范围不符")
            check(entries[uid] == dict(goal=gid, unit=uid, invocation=proof["key"]["invocation_id"],
                                       receipt=proof["receipt_sha256"], steps=1), "执行回执与结算不符")
            if uid == "index":
                material = sorted(inputs, key=lambda i: i["sha256"])
                value = expected
            else:
                material = [inputs[files.index(uid)]]
                value = encode(material[0]["sha256"])
            check(proof["inputs"] == material and proof["output_sha256"] == sha(value)
                  and req["output"] == [f"work/{gid}/{outputs[uid]}"], "签署对象不符")
        check(sorted(reviewed) == (["index"] if wave == 1 else files), "签署波次不符")
    state = data["delivery"]
    check(state["status"] == "completed" and state["verdict"] == "PASS" and state["accepted"] is False
          and state["automaticDeliveryCheck"] and state["integrity_passed"] and state["task_passed"]
          and state["verifiedCapsule"] == state["capsule"], "交付摘录不符")
    print(f"{gid} 复算通过，3 份输入，1 组重复，7 份签名，4 笔结算，未签收。")


if __name__ == "__main__":
    verify(Path(__file__).with_name("evidence.json"))
