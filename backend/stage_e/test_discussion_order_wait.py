"""Two real SQLite connections to a disposable journal. No worker or model."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from orca import decision_record
from . import discussion_order, test_discussion_journal
from .project_intent import DUPLICATES


class ConfirmationWait(TestCase):
    def setUp(self):
        self.journal = j = test_discussion_journal.Journal()
        self.addCleanup(j.doCleanups)
        j.setUp()
        self.body = dict(revision=1, objective=DUPLICATES, confirmation="unused")
        self.args = j.book, j.topic, self.body

    def test_queued_confirmation_rechecks_revocation_before_read(self):
        j = self.journal
        with j.book._db(write=True) as ordinary:
            self.assertEqual(ordinary.execute("PRAGMA busy_timeout").fetchone(), (5000,))
        attempting = Event()
        waits = []

        def observe(*args, **kwargs):
            db = sqlite3.connect(*args, **kwargs)
            waits.append(db.execute("PRAGMA busy_timeout").fetchone()[0])
            db.set_trace_callback(lambda sql: attempting.set() if sql == "BEGIN IMMEDIATE" else None)
            return db

        with ThreadPoolExecutor(1) as pool, patch.object(j.book, "_read", wraps=j.book._read) as read, \
                patch.object(decision_record, "sqlite3", SimpleNamespace(connect=observe)):
            with closing(sqlite3.connect(j.file)) as first:
                first.execute("BEGIN IMMEDIATE")
                waiting = pool.submit(discussion_order.submit, *self.args)
                self.assertTrue(attempting.wait(10))
                j.grant.return_value = False
                first.rollback()
            with self.assertRaisesRegex(Refusal, "DISCUSSION_GRANT_REVOKED"):
                waiting.result(timeout=10)
            read.assert_not_called()
        self.assertEqual(waits, [30000])

    def test_expired_wait_does_not_restart_confirmation(self):
        j = self.journal
        with closing(sqlite3.connect(j.file)) as first, patch.object(discussion_order, "ORDER_WAIT_SECONDS", 0.01), \
                patch.object(j.book, "_db", wraps=j.book._db) as enter, patch.object(j.book, "_read") as read:
            first.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError) as caught:
                discussion_order.submit(*self.args)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            enter.assert_called_once()
            read.assert_not_called()
