"""Owner partition, replay and concurrency tests. No worker or model required."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from batch2_protocol import Refusal

from .dialogue_store import Conflict
from .dialogue_templates import handle
from .personal_space import open_space


class Templates(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.host = open_space(self.home, create=True)
        self.item = dict(action="create", id=str(uuid4()), title="下周计划", text="整理 {{主题}}\n请注明依据。")

    def call(self, body=None):
        response = handle(self.host, body)
        self.assertEqual(response["version"], 1)
        self.assertIs(response["actionAllowed"], False)
        return response["templates"]

    def test_read_only_until_explicit_save_and_owner_scope(self):
        self.assertEqual(self.call(), [])
        with self.host.deliberations._db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='dialogue_templates'").fetchone())
        saved = self.call(self.item)
        self.assertEqual(saved, [dict(id=self.item["id"], title=self.item["title"], text=self.item["text"],
                                     revision=1, archived=False)])
        self.host = open_space(self.home)
        self.assertEqual(self.call(), saved)
        self.assertFalse(self.host.workbench.list_goals())
        with TemporaryDirectory() as root:
            other = open_space(Path(root), create=True)
            self.assertEqual(handle(other, None)["templates"], [])
            with self.assertRaises(Conflict):
                handle(other, dict(action="archive", id=self.item["id"], revision=1))
            handle(other, dict(self.item, text="另一个空间"))
        self.assertEqual(self.call(), saved)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        with self.assertRaises(Refusal):
            self.call()
        with self.assertRaises(Refusal):
            self.call(self.item)

    def test_versions_archive_restore_and_replay(self):
        self.call(self.item)
        edit = dict(self.item, action="edit", text="草稿\n未发送", revision=1)
        self.assertEqual(self.call(edit)[0]["text"], edit["text"])
        with self.assertRaises(Conflict):
            self.call(edit)
        change = dict(action="archive", id=self.item["id"], revision=2)
        archived = self.call(change)
        self.assertTrue(archived[0]["archived"])
        self.assertEqual(self.call(self.item), archived)
        for bad in [dict(self.item, title="改动"), dict(edit, revision=3), dict(change, revision=3),
                    dict(change, action="restore")]:
            with self.assertRaises(Conflict):
                self.call(bad)
        restored = self.call(dict(change, action="restore", revision=3))
        self.assertEqual(restored, [dict(archived[0], revision=4, archived=False)])
        self.assertEqual(self.call(self.item), restored)

    def test_concurrent_creation_and_competing_edit(self):
        def attempt(text):
            try:
                return self.call(dict(self.item, action="edit", text=text, revision=1))[0]["text"]
            except Conflict:
                return None
        with ThreadPoolExecutor(4) as pool:
            copies = list(pool.map(self.call, [self.item]*4))
            self.assertTrue(all(len(rows) == 1 and rows[0]["revision"] == 1 for rows in copies))
            winners = list(filter(None, pool.map(attempt, ["一", "二", "三", "四"])))
        self.assertEqual(winners, [self.call()[0]["text"]])
        self.assertEqual(self.call()[0]["revision"], 2)

    def test_reject_invalid_fields_and_keep_text_literal(self):
        for change in [dict(title=" "), dict(title="名\n字"), dict(title="长"*57), dict(id=None),
                       dict(text="\0"), dict(text=" \n "), dict(text="长"*1201), dict(text="\ud800"),
                       dict(action="send"), dict(action="edit", revision=True), dict(owner="别人"),
                       dict(actionAllowed=True), dict(room=str(uuid4())), dict(text=False)]:
            with self.subTest(change=change), self.assertRaises(Conflict):
                self.call(dict(self.item, **change))
        self.assertEqual(self.call(), [])
        literal = "<img> {{主题}}\n".ljust(1200, "🌸")
        self.assertEqual(self.call(dict(self.item, text=literal))[0]["text"], literal)
