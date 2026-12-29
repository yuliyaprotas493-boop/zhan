"""Replay signed review records with production verifiers. No model or project startup.

Run python3 -IB scripts/test_zhan_review_protocol.py from a full checkout.
The three public failure cases run without external inputs. For historical positives set
ZHAN_TEST_CHANGE_PROOF and ZHAN_TEST_CHANGE_AUDIT as in test_change_proof.py. For v2 set
ZHAN_TEST_REVIEW_BUNDLE to the original exported proof ZIP and ZHAN_TEST_REVIEW_TRUST
to the separately supplied public identity JSON. No private key is needed or read.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "backend"))
from batch2_protocol import Refusal
from stage_e import change_proof, development_queue, test_change_proof
from stage_e.change_archive import archive
sys.path.insert(0, str(ROOT / "scripts"))
from zhan_change_proof import _load

CONTROLS = ROOT / "docs/batch3/round22-audit/controls33"
SAMPLES = os.environ.get("ZHAN_TEST_CHANGE_PROOF")
AUDIT = os.environ.get("ZHAN_TEST_CHANGE_AUDIT")
BUNDLE = os.environ.get("ZHAN_TEST_REVIEW_BUNDLE")
TRUST = os.environ.get("ZHAN_TEST_REVIEW_TRUST")
BASE = "87f44477a7b50bc913c79439b01b572b52e7801b"
CASES = {"fold34":"6c100b034cd1", "show34":"bc2917b7dc62", "ctrl34":"3f52254e9e0e"}


def checksum(raw):
    return sha256(raw).hexdigest()


def changes(name, request):
    if SAMPLES:
        return (Path(SAMPLES) / name / "export390/changes.zip").read_bytes()
    # For Git checkouts without exported ZIPs, require a byte-identical rebuild.
    trial = json.loads(request)
    output, = trial["outputs"]
    path = output.removeprefix("candidate/")
    if path not in {"src/stage-e-genui/v9/MemberDirectory.tsx", "src/stage-e-genui/v9/Wishes.tsx"}:
        raise AssertionError("Unexpected public baseline")
    before = subprocess.check_output(["git", "show", BASE+":"+path], cwd=ROOT)
    with TemporaryDirectory() as tmp:
        (Path(tmp) / "original").write_bytes(before)
        after = subprocess.check_output(["patch", "--silent", "--batch", "--fuzz=0", "-o", "-", "original"],
                                        cwd=tmp, input=trial["patch"].encode())
    return archive({path:(before,after)}, checksum(request))


def control(name):
    folder = CONTROLS / name
    request = (folder / "request.json").read_bytes()
    rid = checksum(request)
    review = (CONTROLS / f"review-{CASES[name]}.json").read_bytes()
    key = "review/" + checksum(review)
    files = {"trial.json": request, "trial.decision": (folder / "decision.json").read_bytes(),
             "evidence.json": (CONTROLS / f"trial-{rid[:12]}.json").read_bytes(),
             "changes.zip": changes(name, request),
             key+".json": review, key+".sig": bytes.fromhex((folder / "review.hex").read_text())}
    log = (CONTROLS / "pack-gap/reproduce.log").read_text().splitlines()
    for item, raw in files.items():
        if f"{item} {checksum(raw)} {len(raw)}" not in log:
            raise AssertionError(f"{name} {item} differs from published failure")
    return files, json.loads((CONTROLS / f"reviewer-{name}.json").read_bytes())


def queue_check(files, trust, *, inspect_proof=True):
    """Exercise the queue readers on isolated copies, never queue/submit/advance a task."""
    host = SimpleNamespace(trusted_reviewer=trust)
    raw = files["trial.json"]
    with TemporaryDirectory() as tmp:
        decision = Path(tmp) / (checksum(raw)+".decision")
        decision.write_bytes(files["trial.decision"])
        verdict, _ = development_queue._read_decision(decision)
        row = development_queue._decision(host, decision.stem, verdict)
        issue = None
        if inspect_proof:
            path = decision.with_suffix(".evidence")
            if "evidence.json" in files:
                path.write_bytes(files["evidence.json"])
            _, issue = development_queue._evidence(host, path, raw, verdict)
        return row, issue


class ReviewProtocol(unittest.TestCase):
    def test_public_pack_failures(self):
        for case in CASES:
            with self.subTest(case=case):
                files, trust = control(case)
                self.assertNotIn("methods", json.loads(files["evidence.json"]))
                # The v1 decision itself was authentic. Do not repair the missing field.
                # Directly apply today's content check. v1 never required the queue to read it.
                row, issue = queue_check(files, trust)
                self.assertEqual(issue, "invalid")
                self.assertEqual(row["evidence"], checksum(files["evidence.json"]))
                with self.assertRaises(ValueError):
                    change_proof.verify(files, trust)

    @unittest.skipUnless(SAMPLES and AUDIT, "provide existing signed v1 snapshots")
    def test_historical_single_and_multi_file(self):
        cases = test_change_proof.SignedTests
        cases.setUpClass()
        for files in (cases.single, cases.multi):
            with self.subTest(trial=checksum(files["trial.json"])):
                self.assertEqual(json.loads(files["trial.json"])["protocol"], change_proof.TRIAL_V1)
                row, _ = queue_check(files, cases.trusted, inspect_proof=False)
                result = change_proof.verify(files, cases.trusted)
                self.assertEqual((row["request"], row["evidence"]), (result["trial"], result["evidence"]))
                self.assertEqual(queue_check(files, cases.trusted), (row, None))


@unittest.skipUnless(BUNDLE and TRUST, "provide an exported signed v2 bundle and separate public trust record")
class SignedProtocolV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = _load(Path(BUNDLE))
        cls.trust = json.loads(Path(TRUST).read_bytes())
        if json.loads(cls.files["trial.json"])["protocol"] != change_proof.TRIAL_V2:
            raise AssertionError("Expected a signed v2 trial")

    def test_same_originals(self):
        row, issue = queue_check(self.files, self.trust)
        self.assertIsNone(issue)
        result = change_proof.verify(self.files, self.trust)
        self.assertEqual((row["request"], row["evidence"]), (result["trial"], result["evidence"]))

    def test_missing_or_byte_changed_original(self):
        missing = self.files.copy()
        del missing["evidence.json"]
        changed = dict(self.files, **{"evidence.json": self.files["evidence.json"] + b" "})
        for files, expected in ((missing, "missing"), (changed, "mismatch")):
            with self.subTest(expected=expected):
                self.assertEqual(queue_check(files, self.trust)[1], expected)
                with self.assertRaises(ValueError):
                    change_proof.verify(files, self.trust)

    def test_other_identity_or_public_key(self):
        other = json.loads((CONTROLS / "reviewer-fold34.json").read_bytes())
        for field in ("member", "instance", "family", "public_key"):
            with self.subTest(field=field):
                wrong = dict(self.trust)
                wrong[field] = other[field] if field == "public_key" else wrong[field]+"-other"
                self.assertNotEqual(wrong, self.trust)
                if field == "public_key":
                    with self.assertRaises(Refusal):
                        queue_check(self.files, wrong)
                else:
                    self.assertEqual(queue_check(self.files, wrong)[1], "invalid")
                with self.assertRaises(ValueError):
                    change_proof.verify(self.files, wrong)

    def test_request_and_decision_cannot_be_swapped(self):
        old = CONTROLS / "fold34"
        for name, original in (("trial.json", "request.json"), ("trial.decision", "decision.json")):
            with self.subTest(name=name):
                mixed = self.files.copy()
                mixed[name] = (old / original).read_bytes()
                with self.assertRaises(Refusal):
                    queue_check(mixed, self.trust)
                with self.assertRaises(ValueError):
                    change_proof.verify(mixed, self.trust)

    def test_ambiguous_decision(self):
        raw = self.files["trial.decision"]
        duplicate = b'{"record": null,' + raw.lstrip()[1:]
        files = dict(self.files, **{"trial.decision": duplicate})
        with self.assertRaises(Refusal):
            queue_check(files, self.trust)
        with self.assertRaises(ValueError):
            change_proof.verify(files, self.trust)

    def test_signature_covers_evidence_digest(self):
        # Change the digest and bytes together. Keep the only original signature untouched.
        decision = json.loads(self.files["trial.decision"])
        proof = self.files["evidence.json"] + b" "
        decision["record"]["evidence"] = checksum(proof)
        files = dict(self.files, **{"trial.decision": json.dumps(decision).encode(), "evidence.json": proof})
        with self.assertRaises(Refusal):
            queue_check(files, self.trust)
        with self.assertRaises(ValueError):
            change_proof.verify(files, self.trust)

    def test_content_errors_independent_of_signature(self):
        # Content-only negative cases have no signature. Match the digest so it cannot mask a schema bug.
        raw = self.files["trial.json"]
        row = json.loads(self.files["trial.decision"])["record"]
        for field, invalid in (("methods", (None, [], "not a list", [""], ["ok", 1])),
                               ("rawLogs", (None, {}, ["not an object"], {"run": " "}, {"run": 1}))):
            for value in invalid:
                with self.subTest(field=field, value=value):
                    evidence = json.loads(self.files["evidence.json"])
                    if value is None:
                        del evidence[field]
                    else:
                        evidence[field] = value
                    proof = json.dumps(evidence, ensure_ascii=False).encode()
                    with self.assertRaises(ValueError):
                        change_proof.check_trial_evidence(raw, dict(row, evidence=checksum(proof)), proof, self.trust)


if __name__ == "__main__":
    unittest.main(verbosity=2)
