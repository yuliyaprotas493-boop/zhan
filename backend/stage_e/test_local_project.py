"""Offline inventory, real grants and receipts. No reviewer credentials or signatures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import Refusal
from .local_project import open_project


class LocalProject(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root, self.src = base / "private", base / "src"
        self.src.mkdir()
        (self.src / "b").write_bytes(b"abc")
        (self.src / "sub").mkdir()
        (self.src / "sub/a").write_bytes(b"abc")
        self.text = "生成文件摘要清单"

    def test_submit_restart_revoke(self):
        host = open_project(self.root, self.src, self.text)
        try:
            with self.assertRaises(Refusal):
                host.submit_text(self.text + "并发布", request_id="one")
            v = host.submit_text(self.text, request_id="one")
            self.assertEqual(v["status"], "awaiting_review")
            rows = host.workbench.meta(v["id"])["delegation"]["history"]
            self.assertEqual(len(rows), 2)
            self.assertEqual(len({r["member_id"] for r in rows}), 2)
            self.assertIsNone(host.trusted_reviewer)
            self.assertIsNone(host.retain)
            raw = {p: p.read_bytes() for p in host.root.glob("units/*/runtime/receipts/*.json")}
            self.assertEqual(len(raw), 2)
            kinds = [json.loads(p.read_bytes())[0] for p in (self.root / "records").iterdir()]
            self.assertEqual(kinds.count("inventory-check"), 2)
            self.assertNotIn("review", kinds)
        finally:
            host.close()
        host = open_project(self.root, self.src, self.text)
        self.addCleanup(host.close)
        registry = host.ports["C"].target.registry("local")
        for r in rows:
            self.assertEqual(registry.get_member(r["member_id"])["kind"], "formal")
            assignment = registry.get_assignment(host.resolve(r["appointment_id"])["assignment_id"])
            self.assertEqual(assignment["member_id"], r["member_id"])
        self.assertEqual(host.submit_text(self.text, request_id="one")["id"], v["id"])
        self.assertEqual(host.advance(v["id"])["status"], "awaiting_review")
        (self.root / "REVOKED").touch()
        with self.assertRaises(Refusal):
            host.view(v["id"])
        with self.assertRaises(Refusal):
            host.submit_text(self.text, request_id="two")
        self.assertEqual({p: p.read_bytes() for p in host.root.glob("units/*/runtime/receipts/*.json")}, raw)

    def test_record_integrity_and_goal_binding(self):
        host = open_project(self.root, self.src, self.text)
        self.addCleanup(host.close)
        with self.assertRaises(Refusal):
            open_project(self.root, self.src, "其他目标")
        ref = host.store("source", {"text": "test"})
        path = self.root / "records" / ref
        path.write_text('["source",{}]')
        with self.assertRaises(Refusal):
            host.resolve(ref)
        with self.assertRaises(Refusal):
            host.store("source", {"text": "test"})
        self.assertEqual(path.read_text(), '["source",{}]')

    def test_no_implicit_rescan(self):
        open_project(self.root, self.src, self.text).close()
        (self.src / "b").write_bytes(b"changed")
        host = open_project(self.root, self.src, self.text)
        self.addCleanup(host.close)
        view = host.submit_text(self.text, request_id="changed")
        self.assertFalse(view["task_passed"])
        hist = host.workbench.meta(view["id"])["delegation"]["history"]
        bad = next(r for r in hist if r["unit_id"] == "file-1")
        self.assertNotEqual(bad["phase"], "awaiting_review")
        self.assertFalse(list(host.root.rglob(bad["invocation_id"] + ".json")))

    def test_invalid_tree(self):
        (self.src / "alias").symlink_to(self.src / "b")
        with self.assertRaises(Refusal):
            open_project(self.root, self.src, self.text)
        with self.assertRaises(ValueError):
            open_project(self.src / "state", self.src, self.text)
