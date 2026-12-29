"""Private trees only. Compare every byte and metadata against stock copytree."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from genorg.org_base import _Store
from performance.state_write import EncodedStore
from performance.workspace_pair import copy_pair
from stage_g.org_runner import IGNORE
from stage_g.artifacts import tree_hashes
from stage_e.evidence_progress import candidate_revision


class Pair(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src, self.left, self.right = [self.root / name for name in ("input", "base", "candidate")]
        self.src.mkdir()

    def build(self):
        return copy_pair(self.src, self.left, self.right, ignore=IGNORE)

    def test_full_copy_metadata_order_and_isolation(self):
        for i, name in enumerate(["a", "b/nested", "目录/空", ".git/data", "target/out", "node_modules/x",
                                  "dir/__pycache__/x", "x.pyc", "a.txt", "z/1"]):
            p = self.src / name
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(b"ab\0\xff"*i)
            p.chmod(0o750 if i%2 else 0o640)
            os.utime(p, ns=(1700000000000000001, 1700000000123456789))
        (self.src / "empty").mkdir()
        os.link(self.src / "a.txt", self.src / "alias")
        (self.src / "bin").write_bytes(bytes(range(256))*3333)
        try:
            os.setxattr(self.src / "a", "user.synthetic", b"copy")
        except OSError:
            pass
        reference = self.root / "reference"
        shutil.copytree(self.src, reference, ignore=IGNORE, symlinks=False)
        counts = self.build()
        self.assertEqual(counts["source_bytes"], sum(p.stat().st_size for p in reference.rglob("*") if p.is_file()))
        for root in (self.left, self.right):
            self.assertEqual(list(tree_hashes(root).items()), list(tree_hashes(reference).items()))
            self.assertEqual(candidate_revision(root), candidate_revision(reference))
            self.assertEqual(sorted(p.relative_to(root) for p in root.rglob("*")),
                             sorted(p.relative_to(reference) for p in reference.rglob("*")))
        for item in [reference, *reference.rglob("*")]:
            rel = item.relative_to(reference)
            a, b = (self.left / rel, self.right / rel)
            paths = [self.src / rel, item, a, b]
            self.assertEqual(len({(p.stat().st_dev, p.stat().st_ino) for p in paths}), 4)
            self.assertEqual(len({(p.stat().st_mode, p.stat().st_mtime_ns) for p in paths}), 1)
            if item.is_file():
                self.assertEqual(len({p.read_bytes() for p in paths}), 1)
                for p in (a, b):
                    self.assertEqual({x: os.getxattr(p, x) for x in os.listxattr(p)},
                                     {x: os.getxattr(item, x) for x in os.listxattr(item)})
        (self.right / "a.txt").write_text("changed")
        self.assertEqual((self.left / "a.txt").read_bytes(), (self.src / "a.txt").read_bytes())
        self.assertEqual((self.right / "alias").read_bytes(), (self.src / "a.txt").read_bytes())

    def test_existing_dest_or_recursive_layout_never_overwritten(self):
        self.right.mkdir()
        (self.right / "keep").write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertFalse(self.left.exists())
        self.assertEqual((self.right / "keep").read_bytes(), b"keep")
        with self.assertRaises(ValueError):
            copy_pair(self.src, self.src / "x", self.src / "y", ignore=IGNORE)

    def test_symlinks_special_files_and_partial_copy(self):
        src = self.src / "bad"
        src.symlink_to("../missing")
        for mode in ("symlink", "fifo", "write"):
            with self.subTest(mode=mode):
                if mode == "fifo":
                    os.mkfifo(src)
                if mode == "write":
                    src.write_bytes(b"data")
                with patch("os.write", side_effect=OSError("disk full")):
                    with self.assertRaises((OSError, ValueError)):
                        self.build()
                self.assertFalse(self.left.exists())
                self.assertFalse(self.right.exists())
                src.unlink()

    def test_short_write_and_source_changed_during_stream(self):
        source = self.src / "a"
        source.write_bytes(b"z"*64)
        write = os.write
        with patch("os.write", lambda fd, data: write(fd, data[:3])):
            self.build()
        for root in (self.left, self.right):
            self.assertEqual((root / "a").read_bytes(), b"z"*64)
            shutil.rmtree(root)
        read = os.read

        def grow(fd, size):
            data = read(fd, size)
            if data:
                with open(source, "ab") as f:
                    f.write(b"!")
            return data

        with patch("os.read", grow):
            with self.assertRaises(OSError):
                self.build()
        self.assertFalse(self.left.exists())
        self.assertFalse(self.right.exists())

    def test_genorg_store_bytes_sequence_and_fsync_failure(self):
        old, candidate = _Store(self.left), EncodedStore(self.right)
        for i in range(10):
            record = dict(i=i, text='中文\n "x" 🏝', nested=[{"a": True}, None, .05, i])
            events = [] if not i else [record, dict(ix=i)]
            for store in (old, candidate):
                with store.locked():
                    doc = store.load()
                    doc["board"].append(deepcopy(record))
                    store.save(doc, events)
            self.assertEqual(old.state.read_bytes(), candidate.state.read_bytes())
            if i:
                self.assertEqual(old.events.read_bytes(), candidate.events.read_bytes())
        with candidate.locked(), patch("os.fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                candidate.save(candidate.load(), [{"never": "sent"}])
        self.assertEqual(old.state.read_bytes(), candidate.state.read_bytes())
        self.assertEqual(old.events.read_bytes(), candidate.events.read_bytes())

    def test_mixed_kernel_route_short_transfers_and_failure(self):
        (self.src / "tiny").write_bytes(b"tiny")
        (self.src / "big").write_bytes(b"x"*4096)
        sendfile = os.sendfile

        def limited(dst, src, offset, size):
            return sendfile(dst, src, offset, min(117, size))

        with patch("os.sendfile", limited):
            result = copy_pair(self.src, self.left, self.right, ignore=IGNORE, kernel_threshold=4096)
        self.assertEqual(result["source_bytes"], 4 + 4096*2)
        for root in (self.left, self.right):
            self.assertEqual(tree_hashes(root), tree_hashes(self.src))
            shutil.rmtree(root)
        with patch("os.sendfile", return_value=0):
            with self.assertRaises(OSError):
                copy_pair(self.src, self.left, self.right, ignore=IGNORE, kernel_threshold=4096)
        self.assertFalse(self.left.exists())
        self.assertFalse(self.right.exists())
