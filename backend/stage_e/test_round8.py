"""Owner intent, report boundaries and refusal paths. No approval signatures issued."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from hashlib import sha256
from types import SimpleNamespace
import json

from batch2_protocol import Refusal
from .local_project import open_project
from .project_intent import DUPLICATES, OBJECTIVE, preview, confirm
from .project_jobs import inventory_output
from .review_supplement import supplement


class Choice(TestCase):
    def setUp(self):
        self.root = root = Path(self.enterContext(TemporaryDirectory()))
        self.src = root / "src"
        self.src.mkdir()
        for name in ("a", "b"):
            (self.src / name).write_text("same")

    def project(self, allow):
        host = open_project(self.root / str(allow), self.src, OBJECTIVE, duplicates=allow)
        self.addCleanup(host.close)
        host.approved_objective = OBJECTIVE
        return host

    def test_intent_and_scope(self):
        host = self.project(True)
        text = "请帮我找出重复文件"
        for phrase in ["我还没想好", "帮我整理文件", "找出重复文件并删除", "不要查找重复文件", "把所有文件发给我"]:
            with self.assertRaises(Refusal):
                preview(host, phrase)
        with self.assertRaises(Refusal):
            preview(self.project(False), text)
        summary, ref = preview(host, text)
        self.assertEqual(summary["objective"], DUPLICATES)
        self.assertEqual(host.plan(ref)["report"], "duplicates")
        args = dict(text=text, requestId="copy", confirmation=summary["confirmation"])
        with self.assertRaises(Refusal):
            confirm(host, dict(args, text=OBJECTIVE))
        self.assertFalse(host.workbench.list_goals())
        result = confirm(host, args)
        self.assertEqual(result["text"], text)
        self.assertEqual(result["status"], "awaiting_review")
        self.assertEqual(confirm(host, args)["id"], result["id"])
        self.assertFalse(result["deliverable"]["present"])

    def test_unsigned_return_has_no_authority(self):
        host = SimpleNamespace(root=self.root, trusted_reviewer={"public_key":"a1"*32})
        folder = host.root / "review-requests"
        folder.mkdir()
        payload = b"example"
        self.assertEqual(supplement(host, {}, payload), payload)
        path = folder / (sha256(payload).hexdigest()+".return.sig")
        for data in (b"", bytes(64), bytes(65)):
            path.write_bytes(data)
            with self.assertRaises(Refusal):
                supplement(host, {}, payload)
        self.assertFalse(list(self.root.glob("returned-*")))

    def test_no_duplicates_and_unknown_report(self):
        items = [dict(path="a",sha256="1"*64),dict(path="b",sha256="2"*64)]
        name, content = inventory_output(dict(inventory=items, report="duplicates"))
        self.assertEqual(name, "DUPLICATES.json")
        self.assertEqual(json.loads(content), {"groups":[], "filesChecked":2})
        with self.assertRaises(Refusal):
            inventory_output(dict(inventory=items, report="remove"))
