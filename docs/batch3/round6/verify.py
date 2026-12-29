"""Offline consistency check of the public rehearsal evidence, no signing keys."""
import json
from hashlib import sha256
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

root = Path(__file__).resolve().parent
e = root / "evidence"
def read(file):
    return json.loads(file.read_bytes())

identity = read(e / "review/reviewer6.json")
key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(identity["public_key"]))
record = read(e / "acceptance.json")
report = read(e / "verification-report.json")
assert record["binding"]["rehearsal"] and not record["pending"]
assert report["verifiedCapsule"] == record["binding"]["capsule"]
assert report["ownerRequested"] and report["integrity_passed"] and report["task_passed"]
approved = {}
signatures = list((e / "review").glob("*.sig"))
assert len(signatures) == 5
for sig in signatures:
    data = sig.with_suffix(".json").read_bytes()
    key.verify(sig.read_bytes(), data)
    request = json.loads(data)
    assert request["reviewer"] == {k: identity[k] for k in ("member", "family", "instance")}
    check = request["check"]
    assert check["key"]["goal_id"] == record["binding"]["goal"]
    uid = check["key"]["unit_id"]
    iid = check["key"]["invocation_id"]
    raw = (e / "receipts" / (iid + ".json")).read_bytes()
    assert check["receipt_sha256"] == sha256(raw).hexdigest()
    receipt = json.loads(raw)
    assert receipt["status"] == "succeeded" and receipt["invocationId"] == iid
    path, = request["output"]
    content = (e / "SHA256SUMS").read_bytes() if uid == "index" else json.dumps(receipt["output"]).encode()
    checksum = sha256(content).hexdigest()
    assert check["output_sha256"] == checksum
    # D hashes the path map. Stage G binds a sorted list including byte lengths.
    canonical = json.dumps({path: checksum}, sort_keys=True, separators=(",", ":")).encode()
    assert sha256(canonical).hexdigest() == check["bundle"]["artifact_digest"]
    manifest = [dict(path=path, sha256=checksum, bytes=len(content))]
    assert sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest() == record["binding"]["artifacts"][uid]
    approved[iid] = check["receipt_sha256"]
    if uid == "index":
        assert sha256((e / "SHA256SUMS").read_bytes()).hexdigest() == check["output_sha256"]
assert len(approved) == 3 and set(approved) == set(record["experience"])
rows = read(e / "experience.json")
assert len(rows) == len({row["member_id"] for row in rows}) == 3
for row in rows:
    fact, = row["evidence"]
    iid = fact["ref"].split("/")[-1]
    assert row["status"] == "candidate" and approved[iid] == fact["sha256"]
    assert record["experience"][iid] == row["experience_id"]
for line in (e / "SHA256SUMS").read_text().splitlines():
    checksum, name = line.split("  ")
    assert name in ("CONTRACT.md", "ports.json")
    assert sha256((root.parents[1] / "batch2" / name).read_bytes()).hexdigest() == checksum
print("PASS 5 detached signatures, 3 raw receipts, 2 input files, 1 rehearsal acceptance, 3 candidate records")
