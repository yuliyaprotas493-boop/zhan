"""No signing or live project access. Explicit opt-in for two existing signed snapshots."""
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest import TestCase, skipUnless

from .change_archive import archive
from .change_proof import _changes, _waves, verify


class StructuralTests(TestCase):
    def test_untrusted_incomplete_inputs(self):
        for data, trusted in (({}, {}), (None, {}), ({"trial.json": b"{}"}, None)):
            self.assertRaises(ValueError, verify, data, trusted)

    def test_single_file_bytes_and_repackaging(self):
        ref = "a"*64
        original, revised = b"text\r\n", b"revision\n"
        sha = lambda b: sha256(b).hexdigest()
        t = dict(outputs={"candidate/item": sha(revised)}, sources={"item": sha(original)})
        package = archive({"item": (original, revised)}, ref)
        rows, units, manifest = _changes(package, t, ref)
        self.assertEqual(rows, [dict(path="item", before=sha(original), after=sha(revised))])
        self.assertIsNone(manifest)
        self.assertEqual(set(units), {"file-1"})
        for wrong in (package+b"extra", archive({"item": (original, revised)}, "b"*64),
                      archive({"item": (original+b" ", revised)}, ref),
                      archive({"item": (original, revised+b" ")}, ref)):
            self.assertRaises(ValueError, _changes, wrong, t, ref)

    def test_all_outputs_have_the_same_final_history(self):
        units = ["file-1", "file-2", "index"]
        def record(unit, history):
            return unit, history, dict(key=dict(invocation_id=unit), receipt_sha256=unit,
                                       bundle=dict(candidate_ref=unit, contract_ref=unit))
        first = [record(uid, "original") for uid in units[:-1]]
        final = [record(uid, "updated") for uid in units]
        self.assertEqual(_waves(first + final, units), 2)
        self.assertEqual(_waves(first[:1], units[:1]), 1)
        for records in (final, first + final[1:], first + final + first[:1],
                        first + final[:-1] + [record("index", "unrelated")]):
            self.assertRaises(ValueError, _waves, records, units)


_SAMPLES = os.environ.get("ZHAN_TEST_CHANGE_PROOF")
_LOGS = os.environ.get("ZHAN_TEST_CHANGE_AUDIT")


@skipUnless(_SAMPLES and _LOGS, "set ZHAN_TEST_CHANGE_PROOF and ZHAN_TEST_CHANGE_AUDIT for signed examples")
class SignedTests(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(_SAMPLES)
        cls.trusted = json.loads((root/"reviewer.json").read_bytes())

        def read(name, prefix):
            project = root/name
            private = project/"work/private"
            trial, = (private/"trial-requests").glob(prefix+"*.json")
            files = {"trial.json": trial.read_bytes(), "trial.decision": trial.with_suffix(".decision").read_bytes(),
                     "evidence.json": (Path(_LOGS)/f"trial-{prefix}.json").read_bytes(),
                     "changes.zip": (project/"export390/changes.zip").read_bytes()}
            for path in (private/"review-requests").glob("*.json"):
                raw = path.read_bytes()
                if json.loads(raw)["trial"] == trial.stem:
                    files["review/"+path.name] = raw
                    files["review/"+path.stem+".sig"] = path.with_suffix(".sig").read_bytes()
            return files

        cls.multi = read("observer", "e4ecd47a0522")
        cls.single = read("quantity", "4146a4b6e111")

    def test_preflight_and_all_written_reviews(self):
        for files, count, signatures in ((self.multi, 2, 5), (self.single, 1, 1)):
            result = verify(files, self.trusted)
            self.assertEqual(len(result["files"]), count)
            self.assertEqual(result["historyWaves"], count)
            self.assertEqual(result["reviewSignatures"], signatures)
            self.assertEqual(result["package"], sha256(files["changes.zip"]).hexdigest())
            self.assertEqual(result["manifest"] is None, count == 1)
            self.assertEqual(result["trial"], sha256(files["trial.json"]).hexdigest())

    def test_bind_external_identity_and_current_trial(self):
        for field in self.trusted:
            invalid = dict(self.trusted)
            invalid[field] = "0"*64
            self.assertRaises(ValueError, verify, self.multi, invalid)
        for name in ("trial.json", "evidence.json", "trial.decision", "changes.zip"):
            swapped = dict(self.multi)
            swapped[name] = self.single[name]
            self.assertRaises(ValueError, verify, swapped, self.trusted)
        self.assertRaises(ValueError, verify, dict(self.multi, extra=b"extra"), self.trusted)

    def test_reject_damaged_decision_and_review(self):
        decision = json.loads(self.multi["trial.decision"])
        decision["record"]["decision"] = "revise"
        bad = dict(self.multi)
        bad["trial.decision"] = json.dumps(decision).encode()
        self.assertRaises(ValueError, verify, bad, self.trusted)
        bad["trial.decision"] = b'{"record": null,' + self.multi["trial.decision"][1:]
        self.assertRaises(ValueError, verify, bad, self.trusted)
        signatures = [name for name in self.multi if name.endswith(".sig")]
        bad = dict(self.multi)
        bad[signatures[0]], bad[signatures[1]] = bad[signatures[1]], bad[signatures[0]]
        self.assertRaises(ValueError, verify, bad, self.trusted)
        for signature in signatures:
            partial = dict(self.multi)
            del partial[signature]
            self.assertRaises(ValueError, verify, partial, self.trusted)
            del partial[signature[:-4]+".json"]
            self.assertRaises(ValueError, verify, partial, self.trusted)
