"""Offline parity, rollback and change coverage."""
from pathlib import Path
import os
import tempfile
import unittest

from stage_g.artifacts import tree_hashes
from stage_g.scan import CandidateScans, review_material


class Scans(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "candidate"
        self.root.mkdir()
        self.f = self.root / "a"
        self.f.write_text("old")
        self.scan = CandidateScans(self.root, controlled=True)

    def check(self):
        self.assertEqual(tree_hashes(self.root), self.scan.snapshot())

    def test_undeclared_writes_and_renames(self):
        self.check()
        stamp = self.f.stat()
        self.f.write_text("new")
        os.utime(self.f, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.check()
        self.f.rename(self.root / "elsewhere")
        self.check()
        self.f.symlink_to(self.root / "elsewhere")
        self.check()
        self.f.unlink()
        self.check()
        self.scan.cache.clear()
        self.check()
        self.assertEqual(self.scan.verify(), tree_hashes(self.root))

    def test_mismatch_stops_and_reverts(self):
        self.check()
        self.f.write_text("after last scan")
        with self.assertRaises(RuntimeError):
            self.scan.verify()
        self.assertFalse(self.scan.controlled)
        self.check()

    def test_incomplete_review(self):
        base = self.root.parent / "base"
        base.mkdir()
        self.f.write_text("a" * 5001)
        self.assertIsNone(review_material(base, self.root, True)[1])
        self.f.write_text("a" * 5000)
        self.assertIsNotNone(review_material(base, self.root, True)[1])
        (base / "deleted").touch()
        self.assertIsNone(review_material(base, self.root, True)[1])
