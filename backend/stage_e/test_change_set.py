"""Isolated ProjectHost inputs and actual git apply round trips, with no project writes."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import Refusal
from .change_set import compile_changes, patches
from .local_project import _Records, _inventory
from .project_jobs import jobs as plan_jobs, prepare_input
from .project_sources import MAX_TEXT


def edit(path, old, new):
    return dict(path=path, old=old, new=new)


class ChangeSetTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.project = self.home / "source"
        self.project.mkdir()
        self.records = _Records(self.home)

    def inventory(self, data):
        for name, text in data.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return _inventory(self.project, self.records)

    def test_original_coordinates_projecthost_and_git_round_trip(self):
        name = '文 件/标"题.txt'
        before = {name: "甲\r\n中间\r\n乙", "tabs": "a\tb\n", "tail ": "段落\u2028一",
                  "extra": "原样\n", "delete": "清空\n", "many": "第一行\n" + "中\n" * 20 + "尾行\n"}
        after = {name: "乙\r\n中间\r\n丙\r\n", "tabs": "a\tc", "tail ": "段落\u2028二",
                 "extra": "原样\n", "delete": "", "many": "头\n" + "中\n" * 20 + "尾巴\n"}
        inv = self.inventory(before)
        edits = [edit(name, "乙", "丙\r\n"), edit("tabs", "b\n", "c"), edit(name, "甲", "乙"),
                 edit("tail ", "一", "二"), edit("delete", "清空\n", ""),
                 edit("many", "第一行", "头"), edit("many", "尾行", "尾巴")]
        with self.assertRaisesRegex(Refusal, "EDIT_LIMIT"):
            compile_changes(self.project, inv, edits)
        jobs = compile_changes(self.project, inv, edits, limit=5)
        self.assertEqual(jobs, compile_changes(self.project, inv[::-1], edits[::-1], limit=5))
        paths = sorted(set(before) - {"extra"})
        self.assertEqual([j["output"] for j in jobs], ["candidate/" + p for p in paths])
        plan = dict(jobs=jobs, index_ref="summary")
        self.assertIn("index", plan_jobs(plan))
        for job, path in zip(jobs, paths):
            ref, = job["sources"]
            ctx = dict(source_refs=[ref], **self.records.resolve(ref))
            self.assertEqual(prepare_input(self.project, job, ctx, None, plan), after[path])
            self.assertEqual(job["expected_sha256"], sha256(after[path].encode()).hexdigest())
        diff = patches(self.project, inv, json.loads(json.dumps(jobs)))
        self.assertEqual(set(diff), {"forward", "reverse"})
        self.assertEqual(patches(self.project, inv, jobs[::-1]), diff)
        self.assertIn("\\ No newline at end of file", diff["forward"])
        self.assertEqual(_inventory(self.project, self.records), inv)
        copy = shutil.copytree(self.project, self.home / "copy")
        for direction, expected in (("forward", after), ("reverse", before)):
            for mode in (["--check"], []):
                subprocess.run(["git", "apply", *mode, "-"], input=diff[direction].encode(),
                               cwd=copy, check=True, capture_output=True, timeout=10,
                               env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull,
                                    "GIT_CONFIG_NOSYSTEM": "1"})
            self.assertEqual({str(p.relative_to(copy)): p.read_bytes()
                              for p in copy.rglob("*") if p.is_file()},
                             {name: content.encode() for name, content in expected.items()})

    def test_reject_ambiguous_overlapping_and_malformed_edits(self):
        inv = self.inventory({"sample": "aaa012"})
        valid = edit("sample", "01", "a")
        for bad in ([], None, [None], [dict(valid, extra=0)], [dict(valid, old="aa")],
                    [dict(valid, old="")], [dict(valid, new="01")], [dict(valid, old="missing")],
                    [dict(valid, new="\x00")], [dict(valid, new=None)], [dict(valid, old="\ud800")],
                    [valid, valid], [valid, edit("sample", "12", "b")], [valid] * 129,
                    [edit("sample", "0", "01"), edit("sample", "1", "")],
                    [dict(valid, path="../sample")], [dict(valid, path="./sample")],
                    [dict(valid, path="other")], [dict(valid, path="Sample")]):
            with self.subTest(edits=bad), self.assertRaises(Refusal):
                compile_changes(self.project, inv, bad)
        for limit in (0, -1, True, 1.0, 100):
            with self.assertRaises(Refusal):
                compile_changes(self.project, inv, [valid], limit=limit)

    def test_inventory_and_source_boundaries(self):
        inv = self.inventory({"dir/src": "hello", "empty": "", "invalid": b"\xff",
                              "binary": b"x\0y", "large": b"x" * (MAX_TEXT + 1)})
        item = next(i for i in inv if i["path"] == "dir/src")
        edits = [edit("dir/src", "hello", "world")]
        for bad in ([item, item], [item, dict(item, ref="other", path="Dir/SRC")],
                    [item, dict(item, path="else")], [dict(item, ref="")],
                    [dict(item, sha256="0" * 64)], [dict(item, path=".")], [None], None):
            with self.assertRaises(Refusal):
                compile_changes(self.project, bad, edits)
        for name in ("empty", "binary", "invalid", "large"):
            with self.assertRaises(Refusal):
                compile_changes(self.project, inv, [edit(name, "x", "z")])
        with self.assertRaisesRegex(Refusal, "OUTPUT_TOO_LARGE"):
            compile_changes(self.project, inv, [edit("dir/src", "h", "汉" * (MAX_TEXT // 3))])
        long_name = "a" * 231
        more = self.inventory({long_name: "x"})
        with self.assertRaisesRegex(Refusal, "INVALID_PATH"):
            compile_changes(self.project, more, [edit(long_name, "x", "y")])
        path = self.project / "dir/src"
        outside = self.home / "outside"
        os.link(path, outside)
        with self.assertRaises(Refusal):
            compile_changes(self.project, inv, edits)
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(Refusal):
            compile_changes(self.project, inv, edits)

    def test_patch_rechecks_job_and_original(self):
        inv = self.inventory({"x": "red\n", "y": "red\n"})
        job, = compile_changes(self.project, inv, [edit("x", "red", "blue")])
        for bad in ([job, job], [dict(job, output="candidate/y")], [dict(job, output="../x")],
                    [dict(job, op="concat")], [dict(job, new="green")], [dict(job, sources=[])],
                    [dict(job, expected_sha256="0" * 64)], [dict(job, extra=None)], [None], []):
            with self.assertRaises(Refusal):
                patches(self.project, inv, bad)
        (self.project / "x").write_bytes(b"red!")
        with self.assertRaisesRegex(Refusal, "SOURCE_CHANGED"):
            patches(self.project, inv, [job])
