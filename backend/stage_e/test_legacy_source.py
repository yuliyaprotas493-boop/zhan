"""Isolated owner data only. No fallback to ambient config or production."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from .legacy_source import read_snapshot, LegacyInvalid, source_directory


class ReadSnapshot(TestCase):
    def setUp(self):
        home = self.home = Path(self.enterContext(TemporaryDirectory()))
        self.root = home / "read-only"
        self.root.mkdir(mode=0o700)
        self.name = "queue.json"
        self.file = self.root/self.name

    def test_selected_root_allowlist_and_exact_data(self):
        self.assertIsNone(read_snapshot(self.root, self.name))
        self.file.write_bytes(b'{"entries":[]}')
        self.assertEqual(read_snapshot(self.root,self.name),{"entries":[]})
        for denied in ("../queue.json", str(self.file), "config.json", "queue.json/.."):
            with self.assertRaises(LegacyInvalid):
                read_snapshot(self.root,denied)
        self.assertEqual(list(self.root.iterdir()), [self.file])
        self.assertEqual(self.file.read_bytes(),b'{"entries":[]}')

    def test_private_directory_and_unambiguous_files_only(self):
        outer = self.home/self.name
        outer.write_text("{}")
        self.file.symlink_to(outer)
        with self.assertRaises(LegacyInvalid):
            read_snapshot(self.root,self.name)
        self.file.unlink()
        os.link(outer,self.file)
        with self.assertRaises(LegacyInvalid):
            read_snapshot(self.root,self.name)
        self.file.unlink()
        os.mkfifo(self.file, mode=0o600)
        with self.assertRaises(LegacyInvalid):
            read_snapshot(self.root,self.name)
        self.root.chmod(0o755)
        with self.assertRaises(LegacyInvalid):
            source_directory(self.root)

    def test_bad_content_never_treated_as_absent_or_exposed(self):
        for raw in (b'[]',b'{"a":0,"a":1}', b'{"a":NaN}', b'{"a":1e999}',b'{"a":"\\ud800"}', b'\xff'):
            self.file.write_bytes(raw)
            with self.assertRaises(LegacyInvalid) as err:
                read_snapshot(self.root,self.name)
            self.assertNotIn(str(self.home), str(err.exception))
        self.file.write_text("{}")
        with self.assertRaises(LegacyInvalid):
            read_snapshot(self.root,self.name,limit=1)
