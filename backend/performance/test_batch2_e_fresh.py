"""Compare against both independent full implementations on private, static trees."""
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from stage_e.evidence_progress import candidate_revision
from stage_g.artifacts import tree_hashes
from performance.fresh_tree import fresh_hashes, fresh_revision


@unittest.skipUnless(os.name == "posix", "POSIX fast path")
class FullTree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compare(self):
        self.assertEqual(list(fresh_hashes(self.root).items()), list(tree_hashes(self.root).items()))
        self.assertEqual(fresh_revision(self.root), candidate_revision(self.root))

    def test_order_links_and_different_exclusions(self):
        self.compare()
        for name in ("a/z", "a#x", "a.1", "a01", "a/b/c", "a/中文", "a/😀", "a/x.pyc", ".pyc",
                     "a/.pyo", "a/dir.pyc/y", "target/x", ".git/y", "b/__pycache__/c",
                     ".stage_e_logs/f", "a/.stage_e_host_checks/a", ".pytest_cache/g", "node_modules/h"):
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(name.encode())
        (self.root / "broken").symlink_to("missing")
        (self.root / "copy").symlink_to("a")
        (self.root / "a" / "loop").symlink_to("..")
        (self.root / "link").symlink_to("a/z")
        os.mkfifo(self.root / "fifo")
        self.compare()
        before = fresh_revision(self.root)
        hashes = fresh_hashes(self.root)
        (self.root / "target/x").unlink()
        self.assertEqual(fresh_hashes(self.root), hashes)
        self.assertNotEqual(fresh_revision(self.root), before)
        before = fresh_revision(self.root)
        (self.root / ".stage_e_logs/f").unlink()
        self.assertNotEqual(fresh_hashes(self.root), hashes)
        self.assertEqual(fresh_revision(self.root), before)
        self.compare()

    def test_restored_timestamp_same_length_and_nested_edits(self):
        path = self.root / "x"
        path.write_bytes(b"01")
        hashes, revision, old = fresh_hashes(self.root), fresh_revision(self.root), path.stat()
        path.write_bytes(b"02")
        os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.assertNotEqual(hashes, fresh_hashes(self.root))
        self.assertNotEqual(revision, fresh_revision(self.root))
        self.compare()
        rng = random.Random(109)
        for i in range(160):
            parent = self.root.joinpath(*(rng.choice(["ab", "a", "a-b", "目录", "x.pyo"])
                                          for _ in range(rng.randrange(5))))
            parent.mkdir(parents=True, exist_ok=True)
            p = parent / str(i)
            p.write_bytes(rng.randbytes(i))
            if i % 5 == 1:
                p.rename(p.with_suffix(".tmp"))
            if i % 5 == 2:
                p.unlink()
            if i % 10 == 9:
                self.compare()

    def test_io_error_cannot_be_used_as_empty_result(self):
        (self.root / "f").write_bytes(b"x")
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            for compute in (fresh_hashes, fresh_revision):
                with self.assertRaises(PermissionError):
                    compute(self.root)
