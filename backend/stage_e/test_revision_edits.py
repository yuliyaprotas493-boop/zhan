"""Offline intake with synthetic, disposable source and author directories."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from .change_review import _splice
from .change_set import compile_changes, patches
from .project_sources import MAX_TEXT, read_source
from .revision_edits import revision_edits


class RevisionTests(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.project, self.copy = self.home / "base", self.home / "copy"

    def setup_files(self, source, changes):
        inventory = []
        for name, raw in source.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            inventory.append(dict(path=name, sha256=sha256(raw).hexdigest(), ref=str(len(inventory))))
        shutil.copytree(self.project, self.copy)
        for name, raw in changes.items():
            (self.copy / name).write_bytes(raw)
        self.inventory = inventory
        return inventory

    def collect(self):
        return revision_edits(self.project, self.inventory, self.copy)

    def test_byte_exact_compilation_splice_and_patch_round_trip(self):
        before = {"src/甲 乙": "首\r\n同\r\n同\r\n尾".encode(), "clear": b"empty me\r\n",
                  "append": b"a\na\na", "more": b"a\r\nab\r\nx\r\nab\r\nz\r\n",
                  "keep": b"same", "blank": b""}
        changed = {"src/甲 乙": "初🌿\r\n同\r\n同\r\n末".encode(), "clear": b"",
                   "append": b"a\na\na\n", "more": b"a\r\nab\r\nx\r\nac\r\nz\r\n"}
        inv = self.setup_files(before, changed)
        edits = self.collect()
        self.assertEqual(edits, revision_edits(self.project, inv[::-1], self.copy))
        self.assertEqual([e["path"] for e in edits], sorted(changed))
        jobs = compile_changes(self.project, inv, edits)
        for edit, job in zip(edits, jobs):
            path = edit["path"]
            self.assertEqual(_splice(before[path], [edit]), (job["old"], job["new"], changed[path]))
            self.assertEqual(job["expected_sha256"], sha256(changed[path]).hexdigest())
        diff = patches(self.project, inv, jobs)
        self.assertIn("\\ No newline at end of file", diff["forward"])
        self.assertIn("\r\n", diff["reverse"])
        replay = shutil.copytree(self.project, self.home / "replay")
        for direction, expected in (("forward", before | changed), ("reverse", before)):
            # Only the disposable replay directory is visible to git apply.
            subprocess.run(["git", "apply", "-"], input=diff[direction].encode(), cwd=replay,
                           env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull,
                                "GIT_CONFIG_NOSYSTEM": "1"}, capture_output=True, check=True, timeout=10)
            self.assertEqual({str(p.relative_to(replay)): p.read_bytes()
                              for p in replay.rglob("*") if p.is_file()}, expected)
        for path, raw in before.items():
            self.assertEqual((self.project / path).read_bytes(), raw)
            self.assertEqual((self.copy / path).read_bytes(), changed.get(path, raw))

    def test_small_unique_spans_and_overlapping_repeats(self):
        self.setup_files({"a": b"abCde", "b": b"bbb", "c": b"abc", "d": b"abcdef"},
                         {"a": b"abDde", "b": b"bab", "c": b"+abc", "d": b"aBcdEf"})
        self.assertEqual(self.collect(), [
            dict(path="a", old="C", new="D"), dict(path="b", old="bbb", new="bab"),
            dict(path="c", old="a", new="+a"), dict(path="d", old="bcde", new="BcdE")])

    def test_revalidate_every_source_and_detect_concurrent_revision(self):
        inv = self.setup_files({"a": b"abc", "z": b"keep"}, {"a": b"xyz"})
        for source in inv:
            real = source["sha256"]
            source["sha256"] = "0" * 64
            with self.assertRaisesRegex(Refusal, "SOURCE_CHANGED"):
                self.collect()
            source["sha256"] = real

        def replace_root(*args):
            moved = self.copy.rename(self.home / "moved")
            self.copy.mkdir()
            for path in moved.iterdir():
                path.rename(self.copy / path.name)
            moved.rmdir()
            return read_source(*args)

        with patch("stage_e.revision_edits.read_source", side_effect=replace_root):
            with self.assertRaisesRegex(Refusal, "SOURCE_CHANGED"):
                self.collect()

        def change_after_read(*args):
            (self.copy / "a").write_bytes(b"another revision")
            return read_source(*args)

        with patch("stage_e.revision_edits.read_source", side_effect=change_after_read):
            with self.assertRaisesRegex(Refusal, "SOURCE_CHANGED"):
                self.collect()

    def test_no_undeclared_names_removal_rename_or_indirect_entry(self):
        self.setup_files({"dir/x": b"ab", "z": b"text"}, {"dir/x": b"cd"})
        for folder in (self.copy, self.project):
            for name in (".hidden", "extra", "dir/new"):
                path = folder / name
                path.touch()
                with self.assertRaises(Refusal):
                    self.collect()
                path.unlink()
            (folder / "empty").mkdir()
            with self.assertRaises(Refusal):
                self.collect()
            (folder / "empty").rmdir()
            x = folder / "dir/x"
            outside = x.rename(self.home / "outside")
            for substitute in (lambda: None, lambda: x.symlink_to(outside),
                               lambda: os.link(outside, x), lambda: os.mkfifo(x)):
                substitute()
                with self.assertRaises(Refusal):
                    self.collect()
                x.unlink(missing_ok=True)
            outside.rename(x)
            saved = (folder / "dir").rename(self.home / "saved")
            (folder / "dir").symlink_to(saved)
            with self.assertRaises(Refusal):
                self.collect()
            (folder / "dir").unlink()
            saved.rename(folder / "dir")
        alias = self.home / "alias"
        alias.symlink_to(self.copy)
        with self.assertRaises(Refusal):
            revision_edits(self.project, self.inventory, alias)

    def test_invalid_alias_or_metadata(self):
        inv = self.setup_files({"src/x": b"a"}, {"src/x": b"b"})
        for name in ("src/x", "SRC/y", "ｓrc/x", "src/Ｘ", "src", "../x", "src/nul.js"):
            with self.subTest(name=name), self.assertRaisesRegex(Refusal, "INVALID_(INVENTORY|CHANGE_ARCHIVE|PATH)"):
                revision_edits(self.project, inv + [dict(inv[0], path=name, ref="other")], self.copy)
        (self.copy / "src/x").chmod(0o755)
        with self.assertRaises(Refusal):
            self.collect()

    def test_binary_controls_and_limits_on_originals_and_returns(self):
        inv = self.setup_files({"a": b"ok", "b": b"same"}, {"a": b"different"})
        for raw in (b"private\x00", b"private\xff", b"\x1b", b"\xc2\x85", b"x" * (MAX_TEXT + 1)):
            for folder in (self.project, self.copy):
                (folder / "b").write_bytes(raw)
                inv[1]["sha256"] = sha256((self.project / "b").read_bytes()).hexdigest()
                with self.assertRaises(Refusal) as error:
                    self.collect()
                self.assertNotIn("private", str(error.exception))
                (folder / "b").write_bytes(b"same")

    def test_no_change_empty_original_and_five_changes(self):
        self.setup_files({str(n): b"old" for n in range(5)} | {"blank": b""}, {})
        with self.assertRaisesRegex(Refusal, "UNCHANGED_EDIT"):
            self.collect()
        (self.copy / "blank").write_bytes(b"new")
        with self.assertRaises(Refusal):
            self.collect()
        (self.copy / "blank").write_bytes(b"")
        for n in range(5):
            (self.copy / str(n)).write_bytes(b"new")
        with self.assertRaisesRegex(Refusal, "EDIT_LIMIT"):
            self.collect()

    def test_repeated_content_at_byte_limit(self):
        raw = b"z" * MAX_TEXT
        middle = len(raw) // 2
        after = raw[:middle] + b"y" + raw[middle+1:]
        self.setup_files({"large": raw}, {"large": after})
        edit, = self.collect()
        self.assertEqual((edit["old"].encode(), edit["new"].encode()), (raw, after))

    def test_total_original_and_changed_pair_limits(self):
        full = b"x" * MAX_TEXT
        inv = self.setup_files({"a": full, "b": full, "c": b"one"},
                               {"a": b"changed", "b": b"changed", "c": full})
        with self.assertRaisesRegex(Refusal, "SOURCE_LIMIT"):
            self.collect()
        (self.project / "b").write_bytes(b"b")
        inv[1]["sha256"] = sha256(b"b").hexdigest()
        (self.copy / "a").write_bytes(b"y" * MAX_TEXT)
        (self.copy / "b").write_bytes(b"z" * MAX_TEXT)
        self.assertEqual(len(self.collect()), 3)  # Returned tree can exceed the input-only cap.
        # A fourth edit brings changed pairs above the archive's 9 MiB bound.
        for root, raw in ((self.project, b"d"), (self.copy, full)):
            (root / "d").write_bytes(raw)
        inv.append(dict(path="d", sha256=sha256(b"d").hexdigest(), ref="four"))
        with self.assertRaisesRegex(Refusal, "EDIT_LIMIT"):
            self.collect()
