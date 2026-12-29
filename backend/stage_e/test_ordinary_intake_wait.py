"""Ordinary commissioned goals, two SQLite connections and no running worker."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import development_intake as intake, test_engineering_acceptance


class OrdinaryIntakeWait(TestCase):
    def setUp(self):
        self.project = f = test_engineering_acceptance.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.manager = f.host.changes
        self.text = "把第一份测试文件改为 after。"
        self.goal = f.post("goals", dict(text=self.text, requestId="first"))["id"]

    def snapshot(self, db):
        return dict(orders=db.execute("SELECT count(*) FROM development_orders").fetchone()[0],
                    remaining=intake.remaining(self.manager, db),
                    requests=db.execute("SELECT request,goal FROM requests ORDER BY request").fetchall(),
                    aliases=db.execute("SELECT request,goal FROM development_retries ORDER BY request").fetchall(),
                    queued=self.manager.queue.pending.qsize())

    def retry(self, *, revoke):
        starting = Event()
        connect = intake._db

        def observe(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(lambda sql: starting.set() if sql == "BEGIN IMMEDIATE" else None)
            return db

        with ThreadPoolExecutor(1) as pool, closing(connect(self.manager)) as holder:
            holder.execute("BEGIN IMMEDIATE")
            before = self.snapshot(holder)
            self.assertEqual(before, dict(orders=1, remaining=1, requests=[("first", self.goal)],
                                          aliases=[], queued=1))
            with patch.object(intake, "_db", side_effect=observe):
                waiting = pool.submit(self.project.host.submit_text, self.text, request_id="second")
                self.assertTrue(starting.wait(5))
                self.assertFalse(waiting.done())
                if revoke:
                    (self.project.work / "DEVELOPMENT_REVOKED").touch()
                holder.rollback()
                if revoke:
                    with self.assertRaisesRegex(Refusal, "^OWNER_GRANT_REVOKED$"):
                        waiting.result(timeout=5)
                else:
                    self.assertEqual(waiting.result(timeout=5)["id"], self.goal)
            after = self.snapshot(holder)
        return before, after

    def test_ordinary_retry_while_authorized_binds_only_one_alias(self):
        before, after = self.retry(revoke=False)
        self.assertEqual(after, dict(before, aliases=[("second", self.goal)]))

    def test_ordinary_retry_revoked_while_waiting_must_not_bind_alias(self):
        before, after = self.retry(revoke=True)
        self.assertEqual(after, before)
