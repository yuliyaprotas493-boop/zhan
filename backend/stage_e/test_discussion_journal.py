"""Private workspace fixtures only. Transactional checks below the owner HTTP boundary."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from batch2_protocol import Refusal
from .deliberations import Deliberations


class Journal(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.grant = Mock(return_value=True)
        host = SimpleNamespace(root=base, check_discussion_grant=self.grant, scope={"project_id": "p1"},
                               roster_ref="approved")
        self.book = Deliberations(host, create=True)
        self.topic = self.book.record("", dict(requestId="first", text="  想法\n第一版  "))["id"]
        self.book.record(self.topic, dict(requestId="option", kind="option", option="A", expectedRevision=1))
        self.file, = base.glob(".decisions/*.sqlite")
        self.command = dict(requestId="choose", kind="choose", option="A", reason="暂且保留", expectedRevision=2)

    def test_revoke_inside_transaction_rolls_back(self):
        self.grant.side_effect = (True, False)
        with self.assertRaises(Refusal):
            self.book.record(self.topic, self.command)
        self.grant.side_effect = None
        self.assertEqual(self.book.read(self.topic)["revision"], 2)

    def test_revoke_after_commit_does_not_expose_or_duplicate(self):
        self.grant.side_effect = (True, True, False)
        with self.assertRaises(Refusal):
            self.book.record(self.topic, self.command)
        self.grant.side_effect = None
        row = self.book.record(self.topic, self.command)
        self.assertEqual(row["revision"], 3)
        self.assertEqual(row["original"], "  想法\n第一版  ")
        self.assertIn("adviceAtChoice", row["history"][-1])

    def test_missing_material_cannot_be_replaced(self):
        self.file.rename(self.file.with_suffix(".saved"))
        with self.assertRaises(FileNotFoundError):
            self.book.record(self.topic, self.command)
        self.assertFalse(self.file.exists())

    def test_private_partition(self):
        self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        self.file.chmod(0o640)
        with self.assertRaises(ValueError):
            self.book.read(self.topic)

    def test_truncated_event_blocks_write(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("DELETE FROM notes WHERE version=2")
        with self.assertRaises(ValueError):
            self.book.record(self.topic, self.command)

    def test_modified_original_blocks_read(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE notes SET body=replace(body,'第一版','修改') WHERE version=1")
        with self.assertRaises(ValueError):
            self.book.read(self.topic)

    def test_orphaned_history_is_not_an_empty_notebook(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("DELETE FROM topics")
        with self.assertRaises(RuntimeError):
            self.book.read("")

    def test_normalized_option_duplicate_cannot_reset_a_choice(self):
        self.book.record(self.topic, self.command)
        with self.assertRaises(ValueError):
            self.book.record(self.topic, dict(requestId="alias", kind="option", option="ａ", expectedRevision=3))
        self.assertEqual(self.book.read(self.topic)["selected"], "A")
