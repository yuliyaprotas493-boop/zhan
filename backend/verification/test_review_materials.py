"""Recheck the exact same review inputs without trusting a prior traversal."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from stage_e.work_site import materials
from . import review_mandate
from .review_sources import checksum, digest, encode


class BoundMaterialChecks(TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory())).resolve() / ".store" / "project"
        self.root = self.data / "samples"
        self.root.mkdir(parents=True, mode=0o700)
        self.data.chmod(0o700)
        self.files = {"one/app.ts": b"one\n", "two/note.txt": "测\r\n".encode()}
        for name, raw in self.files.items():
            target = self.root / name
            target.parent.mkdir()
            target.write_bytes(raw)
        self.source = {k: checksum(v) for k, v in self.files.items()}
        self.seal = self.data / "project.json"
        self.seal.write_bytes(encode(dict(sources=digest(self.source))))

    def collect(self):
        return materials(self.root, self.source, sealed=True)

    def test_one_content_hash_per_file_each_time(self):
        (self.root / "empty").mkdir()
        with mock.patch.object(review_mandate, "checksum", wraps=checksum) as hashed:
            for _ in range(2):
                self.assertEqual(self.collect(), self.files)
            self.assertCountEqual([c.args[0] for c in hashed.call_args_list], list(self.files.values()) * 2)
        self.assertEqual(materials(self.root, sealed=True), self.files)
        self.assertRaises(ValueError, materials, self.root, self.source)

    def during_sibling(self, change):
        prior = []

        def after_read(raw):
            if prior:
                change(prior[0])
            prior.extend(self.root / k for k, v in self.files.items() if v == raw)
            return checksum(raw)

        with mock.patch.object(review_mandate, "checksum", side_effect=after_read):
            self.assertRaises(ValueError, self.collect)
        self.assertEqual(len(prior), 2)

    def test_changed_seal_midway(self):
        self.during_sibling(lambda _: self.seal.write_bytes(encode(dict(sources="0" * 64))))

    def test_added_file_under_earlier_directory(self):
        self.during_sibling(lambda earlier: earlier.with_name("extra.txt").write_bytes(b"extra"))

    def test_same_size_change_with_original_mtime(self):
        def overwrite(path):
            info = path.stat()
            path.write_bytes(b"x" * info.st_size)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))

        self.during_sibling(overwrite)
        self.assertRaises(ValueError, self.collect)
