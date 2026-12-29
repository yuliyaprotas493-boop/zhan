"""Recompute the frozen cost comparison. Does not sign, dispatch or open a live workspace."""
from hashlib import sha256
import json
from verification.review_costs import rebuild
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

E = Path(__file__).resolve().parent / "evidence"
PIN = "7bd2f889534e338534432496a4e8c385103f7057dfc49f91b57bab529df6997b"


def checksum(raw):
    return sha256(raw).hexdigest()


def digest(obj):
    return checksum(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def read(name):
    return json.loads((E / name).read_bytes())


def originals():
    files = {f.name:f.read_bytes() for f in sorted((E/"input").iterdir())}
    assert set(files) == {"预算.json", "租用.json", "购入.json", "定制.json"}
    items = []
    for name, data in files.items():
        descriptor = dict(path=name, sha256=checksum(data))
        ref = digest(["source", dict(text=json.dumps(descriptor, sort_keys=True))])
        items.append(dict(sha256=checksum(data), ref=ref, size=len(data)))
    basis, expected = rebuild(files)
    result = (E/"browser/COSTS.json").read_bytes()
    assert expected == result and basis["budgetFen"] == 500000
    assert json.loads(result)["bands"] == [
        {"from":3, "through":5, "best":["租用"]},
        {"from":6, "through":6, "best":["租用", "购入"]},
        {"from":7, "through":12, "best":["购入"]}]
    return result, items


def recovery(meta, report):
    before = read("first-report.json")
    assert before["failing"] == ["authorization_boundary"] and before["verdict"] == "FAIL"
    assert before["verifiedCapsule"] == meta["capsule"]["integrity"]
    assert not before["integrity_passed"] and before["task_passed"]
    check, = [c for c in report["checks"] if c["name"] == "authorization_boundary"]
    assert check["status"] == "pass" and check["mode"] == "linux-trial-v1"
    assert check["files"] == len(read("package-manifest.json")["sha256"]) + 1 == 137
    assert check["manifestSha256"] == checksum((E/"package-manifest.json").read_bytes())
    assert check["revision"] == read("package-manifest.json")["revision"]
    current = read("upgrade-report.json")
    assert current["verifiedCapsule"] == report["verifiedCapsule"]
    assert current["task_passed"] and current["integrity_passed"] and current["automaticDeliveryCheck"]
    assert current["verdict"] == "PASS" and current["runs"][0]["peak_tree_rss_bytes"] > 0
    last, = [c for c in current["checks"] if c["name"] == "authorization_boundary"]
    assert last["manifestSha256"] == checksum((E/"upgrade-manifest.json").read_bytes())
    assert last["revision"] == read("upgrade-manifest.json")["revision"] and last["files"] == 138
    prior = (E/"before-restart.sha256").read_text().splitlines()
    assert len(prior) == 24
    for line in prior:
        h, raw = line.split("  ")
        if raw.endswith("/meta.json"):
            # The complete workspace is private. Only the frozen projection is shipped.
            assert raw == f"goals/{meta['goalId']}/meta.json"
        else:
            folder = "review" if "/review-requests/" in raw else "receipts"
            assert checksum((E/folder/Path(raw).name).read_bytes()) == h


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
    assert goal["report"] == "方案成本比较" and goal["summary"] == "已复算" and goal["paraphrased"]
    assert meta["text"] == "请帮我比较这几种方案的总成本"
    assert report["automaticDeliveryCheck"] and report["verifiedCapsule"] == meta["capsule"]["integrity"]
    assert report["task_passed"] and report["integrity_passed"] and report["verdict"] == "PASS"
    assert meta["status"] == "completed" and not meta["pending"] and not meta["acceptancePresent"]
    assert not meta["modelCalls"] and meta["attempts"] == {**{f"file-{i}": 1 for i in range(1, 5)}, "index": 1}
    result, inputs = originals()
    recovery(meta, report)
    history = {r["unit_id"]: r for r in meta["history"]}
    assert len(history) == len(meta["history"]) == len(goal["units"]) == 5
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
            expected, content = inputs, result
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
                assert name.endswith("/COSTS.json")
                assert check["method"] == "costs.python-integer-window.v1"
                assert "byteProof" not in check
            else:
                assert "byteProof" not in check and check["method"] == "inventory.python-hashlib.v1"
    assert len(decisions) == len(list((E / "review").glob("*.sig"))) == 9
    assert len(ids) == len(budget["leases"]) == budget["totals"]["settled"] == 5
    assert ids == {r["invocation"] for r in budget["leases"]}
    for lease in budget["leases"]:
        assert lease["goal_id"] == meta["goalId"] and not lease["conflict"]
        assert lease["status"] == lease["dispatch_state"] == "settled"
        assert lease["charged"] == lease["pending"] == lease["reserved"] == 0
    assert all(budget["totals"][k] == 0 for k in ("spent", "prompt", "completion", "unknown_usage"))
    print("PASS 4 sources, 3 cost bands, 5 settled receipts, 9 approvals, package recheck, 0 owner acceptances")


if __name__ == "__main__":
    verify()
