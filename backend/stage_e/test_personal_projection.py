"""A current selection must retain its project identity across waits and recovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
import sqlite3
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from . import development_intake, test_intake_scope_qa as fixture
from .project_routes import dispatch


class PersonalProjection(TestCase):
    def setUp(self):
        self.qa=qa=fixture.IntakeScopeQA()
        self.addCleanup(qa.doCleanups)
        qa.setUp()
        self.idea=qa.idea()
        qa.attach()
        self.path,self.item=qa.selection()
        self.post=dict(preview=self.item["preview"])

    def test_queued_before_revocation_reads_no_notes(self):
        qa=self.qa
        book=qa.personal.deliberations
        waiting=Event()
        original=sqlite3.connect

        def observable(*args,**kwargs):
            conn=original(*args,**kwargs)
            if kwargs.get("timeout")==30.0:
                conn.set_trace_callback(lambda sql:waiting.set() if sql=="BEGIN IMMEDIATE" else None)
            return conn

        file,=qa.personal.root.glob(".decisions/*.sqlite")
        with closing(original(file)) as first, ThreadPoolExecutor(1) as callers:
            first.execute("BEGIN IMMEDIATE")
            with patch.object(sqlite3,"connect",side_effect=observable), patch.object(book,"_read",wraps=book._read) as read:
                future=callers.submit(qa.deny,self.path,self.post)
                try:
                    self.assertTrue(waiting.wait(15))
                    (qa.personal.root.parent/"DELIBERATIONS_REVOKED").touch()
                finally:
                    first.rollback()
                future.result(timeout=30)
                read.assert_not_called()
        self.assertEqual(qa.orders(),[])

    def test_exact_paths_and_explicit_scope(self):
        qa=self.qa
        expected=sorted(row["path"] for row in qa.host.changes.base["inventory"])
        self.assertEqual(self.item["paths"],expected)
        self.assertFalse(any(os.path.isabs(p) or ".." in p.split("/") for p in expected))
        qa.deny(self.path,dict(self.post,paths=expected))
        self.assertEqual(qa.orders(),[])

    def test_committed_handoff_survives_loss_of_the_pointer_write(self):
        qa=self.qa
        with patch.object(development_intake,"_publish",side_effect=OSError("interrupted after storing record")):
            self.assertEqual(dispatch(qa.host,self.path,self.post)[0],503)
        gid,=qa.orders()
        with closing(development_intake._db(qa.host.changes,read_only=True)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM development_pending").fetchone(),(0,))
            ref,=db.execute("SELECT mandate FROM development_orders WHERE goal=?",(gid,)).fetchone()
        self.assertEqual(qa.host.resolve(ref)["body"]["text"],fixture.NEW)
        qa.host.close()
        qa.host=qa.f.open_host(qa.f.work)
        qa.attach()
        path,restored=qa.selection()
        self.assertEqual(restored["goalId"],gid)
        self.assertEqual(qa.call(path,dict(preview=restored["preview"])),{"id":gid})
        self.assertEqual(qa.orders(),[gid])
