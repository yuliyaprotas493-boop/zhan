"""Two read-only orders on one immutable inventory. No reviewer or model."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import Refusal, digest
from .local_project import DUPLICATES, open_project


class Options(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root, self.src = base / "state", base / "src"
        self.src.mkdir()
        self.text = "生成项目文件校验清单"
        for name in ("a", "b"):
            (self.src / name).write_bytes(b"same")

    def test_single_plan_cannot_expand_on_reopen(self):
        host = open_project(self.root, self.src, self.text)
        try:
            self.assertEqual(list(host.approved_options), [self.text])
            with self.assertRaises(Refusal):
                host.submit_text(DUPLICATES, request_id="extra")
            self.assertFalse(host.workbench.list_goals())
        finally:
            host.close()
        with self.assertRaises(Refusal):
            open_project(self.root, self.src, self.text, duplicates=True)

    def test_two_scoped_plans(self):
        host = open_project(self.root, self.src, self.text, duplicates=True)
        try:
            options = host.approved_options.copy()
            self.assertEqual(set(options), {DUPLICATES, self.text})
            base, second = host.plan(options[self.text]), host.plan(options[DUPLICATES])
            self.assertEqual(base["inventory"], second["inventory"])
            self.assertEqual(second["report"], "duplicates")
            self.assertNotIn("report", base)
            db = host.ports["C"].target.registry("local")
            goals = {}
            for text, rid in ((DUPLICATES, "find"), (self.text, "list")):
                ref = options[text]
                original = "请" + text
                result = host._submit_plan(ref, host.plan(ref), rid, original=original)
                gid = goals[text] = result["id"]
                self.assertEqual(result["status"], "awaiting_review")
                meta = host.workbench.meta(gid)
                self.assertEqual(meta["text"], original)
                rows = meta["delegation"]["history"]
                self.assertEqual(len(rows), 2)
                for row in rows:
                    assignment = db.get_assignment(host.resolve(row["appointment_id"])["assignment_id"])
                    self.assertEqual((assignment["authority_ref"], assignment["goal_ref"]), (ref, gid))
                    contract = host.resolve(row["bundle"]["contract_ref"])
                    self.assertEqual(contract["plan_ref"], ref)
                    self.assertEqual(contract["plan_hash"], digest(host.plan(ref)))
                with self.assertRaises(Refusal):
                    host.submit_text(text, request_id="replay")
                if text == DUPLICATES:
                    with self.assertRaises(Refusal):
                        host.submit_text(self.text, request_id=rid)
                self.assertEqual(len(host.workbench.list_goals()), len(goals))
            self.assertEqual(len(set(goals.values())), 2)
        finally:
            host.close()
        with self.assertRaises(Refusal):
            open_project(self.root, self.src, self.text)
        (self.src / "c").write_bytes(b"not in approved inventory")
        host = open_project(self.root, self.src, self.text, duplicates=True)
        self.addCleanup(host.close)
        self.assertEqual(host.approved_options, options)
        for text, gid in goals.items():
            self.assertEqual(host.view(gid)["status"], "awaiting_review")
            with self.assertRaises(Refusal):
                host.submit_text(text, request_id="retry")
        self.assertEqual(len(host.workbench.list_goals()), 2)
        self.assertEqual(len(list(host.root.glob("units/*/runtime/receipts/*.json"))), 4)
        (self.root / "REVOKED").touch()
        for text, gid in goals.items():
            self.assertIsNone(host.plan_for_text(host.scope, text))
            with self.assertRaises(Refusal):
                host.view(gid)
