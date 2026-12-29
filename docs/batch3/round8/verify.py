"""Replay the rehearsal evidence against the supplied independent public key."""
from hashlib import sha256
from pathlib import Path
import json
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

e = Path(__file__).resolve().parent / "evidence"
reviews = e / "review"
identity = json.loads((reviews / "r8reviewer.json").read_bytes())
key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(identity["public_key"]))
meta = json.loads((e / "goal.json").read_bytes())
report = json.loads((e / "verification-report.json").read_bytes())
assert report["automaticDeliveryCheck"] and report["verifiedCapsule"] == meta["capsule"]["integrity"]
assert report["task_passed"] and report["integrity_passed"] and report["verdict"] == "PASS"
assert meta["status"] == "completed" and not meta["acceptancePresent"] and not meta["pending"]
assert meta["attempts"] == {"file-1":1,"file-2":1,"file-3":1,"index":1}
history = {r["invocation_id"]:r for r in meta["history"]}
assert len(history) == 4 and all(r["settled"] and r["phase"] == "reviewed" for r in history.values())
sources = {p.name:p.read_bytes() for p in (e / "input").iterdir()}
assert set(sources) == {"CONTRACT.md","ports.json","copy.md"}
assert sources["CONTRACT.md"] == sources["copy.md"] != sources["ports.json"]
result = (e / "browser/DUPLICATES.json").read_bytes()
assert json.loads(result) == dict(filesChecked=3, groups=[["CONTRACT.md","copy.md"]])
returned, = reviews.glob("*.return.sig")
parent = returned.name.split(".")[0]
old = (reviews / (parent+".json")).read_bytes()
assert sha256(old).hexdigest() == parent and not (reviews / (parent+".sig")).exists()
key.verify(returned.read_bytes(), b"zhan.return.byte-proof.v1\n" + old)
approved = set()
amended = 0
for path in reviews.glob("*.json"):
    if path.name == "r8reviewer.json" or path.stem == parent:
        continue
    payload = path.read_bytes()
    assert sha256(payload).hexdigest() == path.stem
    key.verify(path.with_suffix(".sig").read_bytes(), payload)
    request = json.loads(payload)
    assert request["reviewer"] == {k:identity[k] for k in ("member","instance","family")}
    check = request["check"]
    iid = check["key"]["invocation_id"]
    rec = history[iid]
    assert check["key"]["goal_id"] == meta["goalId"]
    assert check["key"]["unit_id"] == rec["unit_id"]
    raw = (e / "receipts" / (iid + ".json")).read_bytes()
    receipt = json.loads(raw)
    assert receipt["status"] == "succeeded" and receipt["invocationId"] == iid
    assert sha256(raw).hexdigest() == check["receipt_sha256"]
    if rec["unit_id"] == "index":
        extra = request.pop("supplement")
        assert request == json.loads(old)
        assert extra == dict(parent=parent, round=1, reason="byte-proof",
            returnSignature=returned.read_bytes().hex(),
            groups=[dict(paths=["CONTRACT.md","copy.md"], bytesPerFile=len(sources["copy.md"]), identical=True)])
        content = result
        amended += 1
    else:
        source = sorted(sources)[int(rec["unit_id"][-1])-1]
        assert receipt["output"] == sha256(sources[source]).hexdigest()
        content = json.dumps(receipt["output"]).encode()
    name, = request["output"]
    assert check["output_sha256"] == sha256(content).hexdigest()
    manifest = [dict(path=name, sha256=check["output_sha256"], bytes=len(content))]
    assert sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest() == rec["review"]["artifact_digest"]
    if rec["verification"]["history_ref"] == check["bundle"]["history_ref"]:
        approved.add(iid)
assert approved == set(history) and amended == 1
print("PASS 3 inputs, 4 settled receipts, signed return, one evidence revision, independently approved report")
