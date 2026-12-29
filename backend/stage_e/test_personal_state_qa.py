"""Personal spaces must survive lost writes, lost replies and incomplete restores."""
from multiprocessing import get_context
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from .personal_space import open_space, orders
from .project_routes import dispatch
from .routes import PREFIX


def _save_then_exit(root, command, before_commit):
    """Use a real writer. Only the process exit and SQLite cache pressure are injected."""
    host = open_space(root)
    path = PREFIX + "/deliberations"
    if not before_commit:
        code, _, _ = dispatch(host, path, command)
        if code == 200:
            os._exit(72)  # No result delivered to the caller.
        return

    connect = sqlite3.connect

    def small_cache(*args, **kwargs):
        db = connect(*args, **kwargs)
        # Force dirty pages out before COMMIT even on a two-note database.
        db.execute("PRAGMA cache_size=1")
        db.execute("PRAGMA cache_spill=1")

        def interrupt(statement):
            if statement == "COMMIT" and db.total_changes:
                os._exit(71)

        db.set_trace_callback(interrupt)
        return db

    with patch.object(sqlite3, "connect", small_cache):
        dispatch(host, path, command)


class PersonalStateQA(TestCase):
    def setUp(self):
        space = TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)
        self.host = open_space(self.root, create=True)
        self.first = self.request("deliberations", dict(requestId="first", text="周五整理相册。"))
        self.second = dict(requestId="second", text="周末整理书架。", hidePreview=True)

    def request(self, path, body=None, status=200):
        code, result, kind = dispatch(self.host, PREFIX + "/" + path, body)
        self.assertEqual((code, kind), (status, "json"), result)
        return result

    def interrupt(self, *, before_commit):
        process = get_context("spawn").Process(
            target=_save_then_exit, args=(self.root, self.second, before_commit))
        process.start()
        try:
            process.join(90)
            self.assertEqual(process.exitcode, 71 if before_commit else 72)
        finally:
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
        self.host = open_space(self.root)
        self.assertEqual(self.request("deliberations/" + self.first["id"]), self.first)

    def test_interrupted_save_rolls_back_on_reopen(self):
        self.interrupt(before_commit=True)
        self.assertEqual([i["id"] for i in self.request("deliberations")["items"]], [self.first["id"]])
        second = self.request("deliberations", self.second)
        self.host = open_space(self.root)
        self.assertEqual(self.request("deliberations/" + second["id"]), second)
        self.assertEqual(len(self.request("deliberations")["items"]), 2)

    def test_lost_reply_replays_once_without_showing_private_preview(self):
        self.interrupt(before_commit=False)
        items = self.request("deliberations")["items"]
        hidden, = [i for i in items if i["id"] != self.first["id"]]
        self.assertTrue(hidden["hidePreview"])
        self.assertNotIn(self.second["text"], hidden["text"])
        saved = self.request("deliberations/" + hidden["id"])
        self.assertEqual(saved["original"], self.second["text"])
        self.assertEqual(self.request("deliberations", self.second), saved)
        self.request("deliberations", dict(self.second, text="改口"), 409)
        self.assertEqual(self.request("deliberations")["items"], items)

    def test_missing_registry_never_resets_members_or_revised_original(self):
        charter, directory = self.request("constitution"), self.request("directory")
        path = "deliberations/" + self.first["id"]
        revised = self.request(path + "/events", dict(kind="revise", requestId="revision",
                                                     expectedRevision=1, text="请执行相册归档。"))
        registry, = (self.root / "organization").rglob("registry.sqlite3")
        saved = registry.with_suffix(".saved")
        registry.rename(saved)
        try:
            with self.assertRaises((Refusal, ValueError, OSError)):
                open_space(self.root)
            self.assertFalse(registry.exists())
        finally:
            saved.rename(registry)
        self.host = open_space(self.root)
        self.assertEqual(self.request("constitution"), charter)
        self.assertEqual(self.request("directory"), directory)
        self.assertEqual(self.request(path), revised)
        self.assertEqual(revised["original"], self.first["text"])
        self.assertEqual(revised["history"][:1], self.first["history"])
        self.assertFalse(revised["actionAllowed"])
        self.request(path + "/orders", {}, 403)
        self.assertEqual(orders(self.root)["goals"], [])
        self.assertEqual(list(self.host.workbench.root.iterdir()), [])
