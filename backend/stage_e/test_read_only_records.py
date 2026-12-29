"""Content replay is read-only. Missing or invalid records are never recreated by a GET."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase,mock
import os
import sqlite3

from batch2_protocol import Refusal,digest
from . import local_project as project,reuse_grant


class ReadOnlyRecords(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store=project._Records(self.root)
        self.sample=dict(rows=["同版",12,None,False],label="内容")
        self.ref=self.store.store("sample",self.sample)
        self.path=self.root/"records"/self.ref

    def test_replaying_identical_bytes_does_not_publish_or_touch_the_directory(self):
        before=self.path.parent.stat().st_mtime_ns
        with mock.patch.object(project,"NamedTemporaryFile",side_effect=AssertionError("unexpected publication")):
            for _ in range(12):
                self.assertEqual(self.store.store("sample",dict(reversed(self.sample.items()))),self.ref)
            with project.read_only_records():
                self.assertEqual(self.store.store("sample",self.sample),digest(["sample",self.sample]))
        self.assertEqual(before,self.path.parent.stat().st_mtime_ns)

    def test_absence_is_not_repaired_on_reads_and_nested_scope_resets(self):
        self.path.unlink()
        with project.read_only_records():
            with self.assertRaises(Refusal),project.read_only_records():
                self.store.store("sample",self.sample)
            self.assertRaises(Refusal,self.store.store,"sample",self.sample)
            self.assertRaises(Refusal,project._Records,self.root/"unavailable")
            self.assertFalse(self.path.exists())
            with ThreadPoolExecutor(max_workers=1) as pool:
                other=pool.submit(self.store.store,"other",self.sample).result()
            self.assertEqual(self.store.store("other",self.sample),other)
            self.assertFalse(self.path.exists())
        self.assertEqual(self.store.store("sample",self.sample),self.ref)

    def test_same_size_change_noncanonical_bytes_and_links_cannot_pass(self):
        good=self.path.read_bytes()
        for bad in (good.replace(b"12",b"42"),good+b"\n"):
            self.path.write_bytes(bad)
            with self.assertRaises(Refusal):
                self.store.store("sample",self.sample)
            self.assertEqual(bad,self.path.read_bytes())
        self.path.unlink()
        source=self.root/"copy"
        source.write_bytes(good)
        self.path.symlink_to(source)
        self.assertRaises(Refusal,self.store.store,"sample",self.sample)
        self.assertTrue(self.path.is_symlink())
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertRaises(Refusal,self.store.store,"sample",self.sample)

    def test_concurrent_first_publish_then_lookup_is_identical(self):
        self.path.unlink()
        with ThreadPoolExecutor(max_workers=5) as pool:
            ids=list(pool.map(lambda _:self.store.store("sample",self.sample),range(12)))
        self.assertEqual(set(ids),{self.ref})
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])
        self.assertEqual(self.path.stat().st_nlink,1)
        self.assertEqual(self.store.resolve(self.ref),self.sample)

    def test_inspecting_missing_owner_grants_cannot_create_a_database(self):
        manager=SimpleNamespace(wb=SimpleNamespace(root=self.root))
        self.assertRaises(sqlite3.OperationalError,reuse_grant.active,manager)
        self.assertRaises(sqlite3.OperationalError,reuse_grant._head,manager,"g-1234567890")
        self.assertFalse((self.root/".requests.sqlite3").exists())
