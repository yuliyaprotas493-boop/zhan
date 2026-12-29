"""Recompute the frozen handover sample. Does not sign, dispatch or open a live workspace."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

E = Path(__file__).resolve().parent / "evidence"
PIN = "fbd99bbe5028111c8b2822b643fc4eebeda3db53aa1dfa6479121de4204988c8"


def checksum(raw):
    return sha256(raw).hexdigest()


def digest(obj):
    return checksum(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def read(name):
    return json.loads((E / name).read_bytes())


def originals():
    groups = defaultdict(list)
    items, lines = [], []
    for path in sorted((E / "input").rglob("*")):
        if path.is_file():
            name = path.relative_to(E / "input").as_posix()
            data = path.read_bytes()
            groups[data].append(name)
            lines.append(checksum(data) + "  " + name + "\n")
            descriptor = dict(path=name, sha256=checksum(data))
            ref = digest(["source", dict(text=json.dumps(descriptor, sort_keys=True))])
            items.append(dict(sha256=checksum(data), ref=ref, size=len(data)))
    same = sorted((paths, len(data)) for data, paths in groups.items() if len(paths) > 1)
    proof = [dict(paths=p, bytesPerFile=n, identical=True) for p, n in same]
    result = (E / "browser/DUPLICATES.json").read_bytes()
    assert len(items) == 5 and len(same) == 2
    assert json.loads(result) == {"filesChecked": 5, "groups": [p for p, n in same]}
    files = {"SHA256SUMS": "".join(lines), "DUPLICATES.json": result.decode()}
    assert (E / "browser/SHA256SUMS").read_bytes() == files["SHA256SUMS"].encode()
    handover = (E / "browser/HANDOVER.json").read_bytes()
    assert handover == (json.dumps(files, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()
    return handover, items, proof


def verify():
    if not __debug__:
        raise RuntimeError("Run without -O to preserve the evidence checks")
    identity = read("review/reviewer.json")
    raw_key = bytes.fromhex(identity["public_key"])
    public = Ed25519PublicKey.from_public_bytes(raw_key)
    meta, report, budget = read("goal.json"), read("verification-report.json"), read("budget.json")
    packet = read("packet.json")
    goal, = packet["goals"]
    assert checksum(raw_key) == PIN == packet["reviewerFingerprint"]
    assert packet["recomputed"] and packet["rehearsal"] and goal["goal"] == meta["goalId"]
    assert goal["matchingFileNumbers"] == [[1, 3], [2, 4]] and goal["paraphrased"]
    assert meta["text"] == "请帮我检查这些文件，准备交接"
    assert report["automaticDeliveryCheck"] and report["verifiedCapsule"] == meta["capsule"]["integrity"]
    assert report["task_passed"] and report["integrity_passed"] and report["verdict"] == "PASS"
    assert meta["status"] == "completed" and not meta["pending"] and not meta["acceptancePresent"]
    assert not meta["modelCalls"] and meta["attempts"] == {**{f"file-{i}": 1 for i in range(1, 6)}, "index": 1}
    result, inputs, proof = originals()
    history = {r["unit_id"]: r for r in meta["history"]}
    assert len(history) == len(meta["history"]) == len(goal["units"]) == 6
    assert set(history) == {u["unit"] for u in goal["units"]} == set(meta["attempts"])
    ids, decisions = set(), set()
    for unit in goal["units"]:
        uid = unit["unit"]
        record = history[uid]
        iid = record["invocation_id"]
        ids.add(iid)
        raw = (E / "receipts" / (iid + ".json")).read_bytes()
        receipt = json.loads(raw)
        assert receipt["status"] == "succeeded" and receipt["invocationId"] == iid
        assert record["settled"] and record["phase"] == "reviewed" and record["review"]["approved"]
        assert record["member_id"] == unit["member"] != identity["member"] == record["review"]["reviewer_id"]
        if uid == "index":
            expected, content = sorted(inputs, key=lambda i: i["sha256"]), result
        else:
            expected = [inputs[int(uid[5:])-1]]
            assert receipt["output"] == expected[0]["sha256"]
            content = json.dumps(receipt["output"]).encode()
        timing = receipt["builtinTiming"]
        ticks = [int(timing[k]) for k in ("receivedNs", "startedNs", "endedNs", "finishedNs")]
        assert timing["clock"] == "CLOCK_MONOTONIC" and ticks == sorted(ticks)
        versions = unit["versions"]
        assert len(versions) == (1 if uid == "index" else 2)
        assert sum(v["current"] is True for v in versions) == 1
        for version in versions:
            ref = version["request"]
            decisions.add(ref)
            data = (E / "review" / (ref + ".json")).read_bytes()
            assert checksum(data) == ref
            req = json.loads(data)
            assert req["reviewer"] == {k: identity[k] for k in ("member", "instance", "family")}
            assert req["public_key"] == identity["public_key"] and req["plan_ref"] == goal["plan"]
            check = req["check"]
            assert digest(["inventory-check", check]) == req["check_ref"]
            assert check["key"]["goal_id"] == meta["goalId"] and check["key"]["unit_id"] == uid
            assert check["key"]["invocation_id"] == iid
            assert check["receipt_sha256"] == checksum(raw) == unit["receipt"]
            assert check["inputs"] == expected == unit["inputs"]
            assert check["output_sha256"] == checksum(content) == unit["sha256"]
            name, = req["output"]
            manifest = [dict(path=name, sha256=checksum(content), bytes=len(content))]
            assert checksum(json.dumps(manifest, sort_keys=True).encode()) == record["review"]["artifact_digest"]
            assert (check["bundle"]["history_ref"] == record["verification"]["history_ref"]) == (
                version["current"] or uid == "index")
            assert "supplement" not in req
            public.verify((E / "review" / (ref + ".sig")).read_bytes(), data)
            assert version["signature"] == "现有签名有效"
            if uid == "index":
                assert name.endswith("/HANDOVER.json")
                assert check["method"] == "handover.python-byte-comparison-and-sums.v1"
                assert digest(check["byteProof"]) == digest(proof)
            else:
                assert "byteProof" not in check and check["method"] == "inventory.python-hashlib.v1"
    assert len(decisions) == len(list((E / "review").glob("*.sig"))) == 11
    before = (E / "before-resume.sha256").read_text().splitlines()
    assert len(before) == 13
    for line in before:
        h, raw_path = line.split("  ")
        name = Path(raw_path).name
        target = E / ("review" if name.endswith(".sig") else "receipts") / name
        assert checksum(target.read_bytes()) == h
    assert len(ids) == len(budget["leases"]) == budget["totals"]["settled"] == 6
    assert ids == {r["invocation"] for r in budget["leases"]}
    for lease in budget["leases"]:
        assert lease["goal_id"] == meta["goalId"] and not lease["conflict"]
        assert lease["status"] == lease["dispatch_state"] == "settled"
        assert lease["charged"] == lease["pending"] == lease["reserved"] == 0
    assert all(budget["totals"][k] == 0 for k in ("spent", "prompt", "completion", "unknown_usage"))
    print("PASS 5 sources, 2 duplicate groups, 6 settled receipts, 11 approvals, 3 downloads, 0 owner acceptances")


if __name__ == "__main__":
    verify()
