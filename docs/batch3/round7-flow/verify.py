"""Offline reproduction of the rehearsal joins. Trust anchor is the enclosed demo public key."""
import json
from hashlib import sha256
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

e = Path(__file__).resolve().parent / "evidence"
goal = json.loads((e / "goal.json").read_bytes())
report = json.loads((e / "verification-report.json").read_bytes())
assert report["automaticDeliveryCheck"] and not report.get("ownerRequested")
assert report["verdict"] == "PASS" and report["task_passed"] and report["integrity_passed"]
assert report["verifiedCapsule"] == goal["capsule"]["integrity"]
assert goal["status"] == "completed" and not goal["pending"] and not goal["acceptancePresent"]
assert goal["attempts"] == {"file-1": 1, "file-2": 1, "index": 1}
identity = json.loads((e / "review/r7reviewer.json").read_bytes())
key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(identity["public_key"]))
history = {r["invocation_id"]: r for r in goal["history"]}
assert len(history) == 3 and all(r["settled"] and r["phase"] == "reviewed" for r in history.values())
sources = e.parents[2] / "batch2"
sums = [sha256((sources / name).read_bytes()).hexdigest() for name in ("CONTRACT.md", "ports.json")]
index = (e / "browser/SHA256SUMS").read_bytes()
assert index == f"{sums[0]}  CONTRACT.md\n{sums[1]}  ports.json\n".encode()
matches = set()
signatures = list((e / "review").glob("*.sig"))
assert len(signatures) == 5
for sig in signatures:
    payload = sig.with_suffix(".json").read_bytes()
    assert sha256(payload).hexdigest() == sig.stem
    key.verify(sig.read_bytes(), payload)
    request = json.loads(payload)
    assert request["reviewer"] == {k: identity[k] for k in ("member", "instance", "family")}
    check = request["check"]
    assert check["key"]["goal_id"] == goal["goalId"]
    iid = check["key"]["invocation_id"]
    rec = history[iid]
    assert rec["review"]["reviewer_id"] == identity["member"] and rec["review"]["approved"]
    assert rec["unit_id"] == check["key"]["unit_id"]
    raw = (e / "receipts" / (iid + ".json")).read_bytes()
    assert sha256(raw).hexdigest() == check["receipt_sha256"]
    receipt = json.loads(raw)
    assert receipt["invocationId"] == iid and receipt["status"] == "succeeded"
    if rec["unit_id"] == "index":
        content = index
    else:
        assert receipt["output"] == sums[int(rec["unit_id"][-1]) - 1]
        content = json.dumps(receipt["output"]).encode()
    path, = request["output"]
    checksum = sha256(content).hexdigest()
    assert checksum == check["output_sha256"]
    manifest = [dict(path=path, sha256=checksum, bytes=len(content))]
    assert sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest() == rec["review"]["artifact_digest"]
    if rec["verification"]["history_ref"] == check["bundle"]["history_ref"]:
        matches.add(iid)
assert matches == set(history)
print("PASS 5 signatures, 3 settled invocations, 2 files, automatic verification, no owner acceptance")
