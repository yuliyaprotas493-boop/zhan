"""Real Rust and SQLite. Host grants are offline fixtures. No review signature."""
import os
import unittest
from unittest.mock import patch

from batch2_protocol import Refusal
from . import test_project_host
from .local_review import check_inventory, verify_inventory


class LocalReview(unittest.TestCase):
    def setUp(self):
        f = self.f = test_project_host.Project()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(f.root / "ledger.db")))
        self.entries = f.inventory(2, 2)
        self.host = f.core
        self.refs = {}

        def lookup(key, bundle):
            self.refs[key["unit_id"]] = check_inventory(self.host, key, bundle)
            return None

        self.host.review_for = lookup
        view = self.host.submit(f.ref, request_id="inventory")
        self.gid = view["id"]
        self.assertEqual(view["status"], "awaiting_review", f.wb.meta(self.gid)["log"])
        self.assertFalse(view["task_passed"])
        self.assertEqual(len(self.refs), 2)
        self.ref = self.refs["file-1"]

    def test_machine_evidence_is_not_a_review(self):
        self.assertTrue(verify_inventory(self.host, self.ref))
        rec = self.f.resolve(self.ref)
        self.assertEqual(rec["inputs"][0]["sha256"], self.entries[0]["sha256"])
        with self.assertRaises(Refusal):
            self.host.evaluate(rec["key"], rec["bundle"], review_ref=self.ref)
        self.assertEqual(self.host.advance(self.gid)["status"], "awaiting_review")
        self.assertEqual(len(self.f.raw()), 2)

    def test_revocation_precedes_source_read(self):
        self.host.authorize_plan = lambda *_: False
        with patch("stage_e.local_review.read_source", side_effect=AssertionError):
            self.assertFalse(verify_inventory(self.host, self.ref))

    def test_changed_source(self):
        (self.f.project / self.entries[0]["path"]).write_bytes(b"changed")
        self.assertFalse(verify_inventory(self.host, self.ref))

    def test_changed_publication(self):
        (self.f.wb.gdir(self.gid) / "files" / "work" / self.gid / "results/1.json").write_bytes(b"changed")
        self.assertFalse(verify_inventory(self.host, self.ref))

    def test_wrong_record_or_changed_original(self):
        self.assertFalse(verify_inventory(self.host, self.refs["file-2"] + "0"))
        key = self.f.resolve(self.ref)["key"]
        (self.host.folder(key) / "runtime/receipts" / (key["invocation_id"] + ".json")).write_bytes(b"{}")
        self.assertFalse(verify_inventory(self.host, self.ref))

    def test_request_export_does_not_grant_approval(self):
        import json
        from hashlib import sha256
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from .local_review import review_for

        rec = self.f.resolve(self.ref)
        def lookup():
            return review_for(self.host, rec["key"], rec["bundle"])

        self.assertIsNone(lookup())
        directory = self.host.root / "review-requests"
        self.assertFalse(directory.exists())
        public = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        self.host.trusted_reviewer = dict(member="test-only", instance="test-only",
                                          family="test-only", public_key=public.hex())
        from .local_project import read_only_records
        with read_only_records(), self.assertRaises(Refusal):
            lookup()
        self.assertFalse(directory.exists())
        directory.mkdir()
        with read_only_records(), self.assertRaises(Refusal):
            lookup()
        self.assertEqual(list(directory.iterdir()), [])
        self.assertIsNone(lookup())
        request, = directory.glob("*.json")
        payload = request.read_bytes()
        with read_only_records():
            self.assertIsNone(lookup())
        self.assertEqual(request.read_bytes(),payload)
        self.assertEqual(sha256(payload).hexdigest(), request.stem)
        self.assertEqual(json.loads(payload)["check"], rec)
        signature = request.with_suffix(".sig")
        signature.write_bytes(b"invalid")
        self.assertIsNone(lookup())
        signature.write_bytes(bytes(64))
        self.assertIsNone(lookup())
        self.assertEqual(self.host.view(self.gid)["status"], "awaiting_review")
        self.assertEqual(len(self.f.raw()), 2)
