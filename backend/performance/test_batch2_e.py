"""Offline differential and fault injection tests for Stage G candidates."""
import mmap
import os
from pathlib import Path
import random
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from performance.journal import JournalScans, _closed_files
from stage_g.artifacts import diff_trees, tree_hashes
from stage_g.scan import CandidateScans


class Directory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "tree"
        self.root.mkdir()
        self.file = self.root / "a"
        self.file.write_bytes(b"old")
        self.scans = CandidateScans(self.root, controlled=True)

    def check(self):
        want = tree_hashes(self.root)
        got = self.scans.snapshot()
        self.assertEqual(list(want.items()), list(got.items()))
        return got


class Portable(Directory):
    def test_full_is_default_and_does_not_reuse(self):
        self.scans = CandidateScans(self.root)
        self.check()
        with patch.object(Path, "read_bytes", side_effect=OSError):
            with self.assertRaises(OSError):
                self.scans.snapshot()

    def test_nested_and_ordered(self):
        for name in ["x.pyc/ok", "x.pyo/deeper/f", ".pyc", "b/target/file", ".git/index",
                     "n/node_modules/h", "__pycache__/f", "ignored.pyo", "a-b", "a.b",
                     "a b", "目录/😀", "dir/.pyo", "dir.", "q\n/row", "dir/sub/file"]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"text")
        (self.root / "loop").symlink_to(self.root, target_is_directory=True)
        (self.root / "dangling").symlink_to("missing")
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "pipe")
        self.check().clear()
        self.check()
        self.assertEqual(self.scans.verify(), tree_hashes(self.root))

    def test_no_descent_into_ignored_directory(self):
        hidden = self.root / ".git"
        hidden.mkdir()
        real = os.scandir

        def check(path):
            self.assertNotEqual(Path(path), hidden)
            return real(path)

        with patch("os.scandir", check):
            self.assertEqual(list(self.scans.snapshot()), ["a"])

    def test_cache_corruption_does_not_pass_verification(self):
        self.check()
        stamp, _, name = self.scans.cache["a"]
        self.scans.cache["a"] = stamp, "wrong", name
        self.scans.snapshot()
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            self.scans.verify()
        self.assertFalse(self.scans.controlled)
        self.check()

    def test_mid_read_replacement(self):
        real = Path.read_bytes

        def replace(path):
            data = real(path)
            path.write_bytes(b"different")
            return data

        with patch.object(Path, "read_bytes", replace):
            with self.assertRaisesRegex(RuntimeError, "changed during"):
                self.scans.snapshot()
        self.assertEqual(self.scans.cache, {})
        self.check()

    def test_hardlink_not_cached(self):
        os.link(self.file, self.root / "alias")
        self.check()
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.scans.snapshot()
        self.file.write_bytes(b"new")
        self.check()

    def test_randomized_differential(self):
        rng = random.Random(20261226)
        paths = [self.root / str(i % 3) / f"{i}.dat" for i in range(18)]
        for p in paths:
            p.parent.mkdir(exist_ok=True)
        old = self.check()
        for i in range(180):
            p, q = rng.sample(paths, 2)
            op = rng.randrange(6)
            if op == 0:
                p.unlink(missing_ok=True)
            elif op == 1 and p.exists():
                p.replace(q)
            elif op == 2 and p.exists():
                stamp = p.stat()
                p.write_bytes(rng.randbytes(stamp.st_size))
                os.utime(p, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            elif op == 3 and p.exists():
                p.chmod(0o600 if i % 2 else 0o640)
            elif op == 4:
                self.scans.cache.clear()
            else:
                p.write_bytes(rng.randbytes(rng.randrange(1, 40)))
            new = self.check()
            self.assertEqual(diff_trees(old, new), diff_trees(old, tree_hashes(self.root)))
            old = new
        self.assertEqual(old, self.scans.verify())


class Fallback(Directory):
    def test_watch_unavailable(self):
        with patch("performance.journal._watch", side_effect=OSError):
            with JournalScans(self.root) as self.scans:
                self.check()
                self.file.write_bytes(b"new")
                self.check()
                self.assertEqual(self.scans.full_scans, 2)
                self.assertEqual(self.scans.verify(), tree_hashes(self.root))

    def test_damaged_records(self):
        for fragment in [b"", b"short", struct.pack("=iIII", -1, 0x4000, 0, 0),
                         struct.pack("=iIII", 1, 8, 0, 32) + b"x\0"]:
            with patch("os.read", side_effect=[fragment, BlockingIOError()]):
                self.assertIsNone(_closed_files(10, 1))


@unittest.skipUnless(sys.platform == "linux", "requires Linux notifications")
class Journal(Directory):
    def setUp(self):
        super().setUp()
        self.scans = self.enterContext(JournalScans(self.root))
        self.check()
        if self.scans.fallback:
            self.skipTest(self.scans.fallback)

    def test_multiple_writes_and_empty_scan(self):
        old = self.check()
        for change in [b"abc", b"def"]:
            with self.scans.writing("a"):
                self.file.write_bytes(change)
        self.check().clear()
        with patch.object(Path, "read_bytes", side_effect=AssertionError):
            self.assertNotEqual(self.scans.snapshot(), old)
        self.assertIsNone(self.scans.fallback)
        self.assertEqual(self.scans.verify(), tree_hashes(self.root))

    def test_delta_and_fallback(self):
        old = self.check()
        for data in [b"new", b"new", b"old"]:
            with self.scans.writing("a"):
                self.file.write_bytes(data)
            new, changes = self.scans.snapshot_diff()
            self.assertEqual(diff_trees(old, tree_hashes(self.root)), changes)
            self.assertEqual(new, tree_hashes(self.root))
            old = new
        self.file.rename(self.root / "b")
        new, changes = self.scans.snapshot_diff()
        self.assertEqual(diff_trees(old, tree_hashes(self.root)), changes)
        self.assertEqual(new, self.scans.verify())

    def test_lost_notification(self):
        with self.scans.writing("a"):
            self.file.write_bytes(b"new")
        with patch("performance.journal._closed_files", return_value=set()):
            self.check()
        self.assertIsNotNone(self.scans.fallback)
        self.file.write_bytes(b"again")
        self.check()
        self.assertEqual(self.scans.full_scans, 2)

    def test_undeclared_write(self):
        self.file.write_bytes(b"new")
        self.check()
        self.assertEqual(self.scans.full_scans, 1)

    def test_hardlink_topology_and_rename(self):
        os.link(self.file, self.root / "link")
        self.check()
        self.assertEqual(self.scans.full_scans, 1)
        self.file.rename(self.root / "b")
        self.check()
        self.file.symlink_to(self.root.parent)
        self.check()
        self.assertEqual(self.scans.verify(), tree_hashes(self.root))

    def test_new_directory(self):
        (self.root / "d").mkdir()
        (self.root / "d" / "new").touch()
        self.check()
        self.assertEqual(self.scans.full_scans, 1)

    def test_root_replaced(self):
        self.root.rename(self.root.parent / "old")
        self.root.mkdir()
        self.file.write_bytes(b"new")
        self.check()
        self.assertEqual(self.scans.full_scans, 1)

    def test_partial_write(self):
        with self.assertRaises(OSError):
            with self.scans.writing("a"):
                self.file.write_bytes(b"bad")
                raise OSError("out of space")
        self.check()
        self.assertEqual(self.scans.full_scans, 1)

    def test_no_scan_during_write(self):
        with self.scans.writing("a"):
            with self.assertRaises(RuntimeError):
                self.scans.snapshot()
            with self.assertRaises(RuntimeError):
                self.scans.verify()
        self.check()
        self.assertIsNotNone(self.scans.fallback)

    def test_overflow(self):
        with patch("performance.journal._closed_files", return_value=None):
            self.check()
        self.assertIsNone(self.scans._fd)
        self.assertEqual(self.scans.full_scans, 1)

    def test_final_read_detects_out_of_contract_mmap(self):
        with self.file.open("r+b") as f, mmap.mmap(f.fileno(), 0) as data:
            data[:] = b"new"
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            self.scans.verify()
        self.check()
        self.assertEqual(self.scans.full_scans, 1)


class Measurement(unittest.TestCase):
    def test_same_content_write_is_not_an_artifact(self):
        from performance.measure import sample
        for exact in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "tree"
                root.mkdir()
                paths = sorted(root / str(i) for i in range(48))
                result = sample(root, paths, "scandir", 48, 1, 16, CandidateScans,
                                capture=True, exact=exact)
                self.assertEqual(result["artifacts"], 48 if exact else 47)
