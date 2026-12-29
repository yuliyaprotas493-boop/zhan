"""Offline change bundle tests using only temporary material."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZIP_STORED, ZipFile

from batch2_protocol import Refusal
from .change_archive import archive
from .project_sources import MAX_TEXT


TRIAL = "0123456789abcdef" * 4
PAIR = (b"before", b"after")


class ChangeArchiveTests(TestCase):
    def reject(self, files, trial=TRIAL):
        with self.assertRaisesRegex(Refusal, "^INVALID_CHANGE_ARCHIVE$"):
            archive(files, trial)

    def test_reproducible_exact_extraction_and_guide(self):
        files = {
            "src/页面 标题.tsx": ("\ufeff旧版\r\n".encode(), "新版 🌿\n".encode()),
            "src/styles.css": (b"body {\n\tcolor: red;\n}", b"body { color: blue; }"),
            "readme.txt": (b"text", b""),
            "scripts/tool.sh": (b"#!/bin/sh\nexit 1", b"#!/bin/sh\nexit 0"),
        }
        data = archive(files, TRIAL)
        self.assertEqual(data, archive(dict(reversed(files.items())), TRIAL))
        expected = {f"{folder}/{path}": pair[i] for i, folder in enumerate(("修改前", "修改后"))
                    for path, pair in files.items()}
        with ZipFile(BytesIO(data)) as bundle, TemporaryDirectory() as temp:
            self.assertIsNone(bundle.testzip())
            self.assertCountEqual(bundle.namelist(), [*expected, "如何试用.txt"])
            for item in bundle.infolist():
                self.assertEqual(item.external_attr >> 16, 0o100600)
                self.assertEqual(item.compress_type, ZIP_STORED)
                self.assertTrue(item.flag_bits & 0x800)
                self.assertFalse(item.extra or item.comment)
            bundle.extractall(temp)
            root = Path(temp)
            guide = (root/"如何试用.txt").read_text(encoding="utf-8")
            for term in (TRIAL, "独立副本", "备份", "撤回", "未改文件", "SHA-256"):
                self.assertIn(term, guide)
            for name, content in expected.items():
                self.assertEqual((root/name).read_bytes(), content)
                self.assertFalse((root/name).stat().st_mode & 0o111)
                self.assertIn(f"{sha256(content).hexdigest()}  {name}", guide.splitlines())

    def test_invalid_inputs(self):
        for trial in (None, 10, b"0"*64, "a"*63, "a"*65, "a"*64+"\n", "g"*64, TRIAL.upper()):
            self.reject({"a": PAIR}, trial)
        for files in (None, {}, [PAIR], {str(i): PAIR for i in range(5)}, {1: PAIR},
                      {"a": list(PAIR)}, {"a": (b"a",)}, {"a": (b"a", b"b", b"c")},
                      {"a": ("text", b"b")}, {"a": (b"a", bytearray(b"b"))}, {"a": (b"same", b"same")}):
            self.reject(files)
        for bad in (b"\x00", b"\xff", b"\xed\xa0\x80", b"text\x07", b"\x7f", b"\xc2\x85"):
            self.reject({"a": (bad, b"normal")})
            self.reject({"a": (b"normal", bad)})

    def test_limits_on_each_side_and_all_unpacked_text(self):
        a, b = b"a"*MAX_TEXT, b"b"*MAX_TEXT
        self.reject({"a": (a+b"x", b"")})
        self.reject({"a": (b"", a+b"x")})
        files = {"a": (a,b), "b": (b,a), "c": (a[:1024*1024], b"")}
        with ZipFile(BytesIO(archive(files, TRIAL))) as bundle:
            self.assertEqual(len(bundle.read("修改前/a")), MAX_TEXT)
        files["c"] = (files["c"][0], b"x")
        self.reject(files)

    def test_unsafe_components(self):
        for path in ("", "../x", "/x", "x//y", "x/.hidden", "dir/../file", "target/file", "x.pyc",
                     "x/__GOALID__", "D:file.ts", "C:/file.ts", "a/b\\c", "x:y", "x<", 'x"', "x>", "x|",
                     "a?b", "dir/*", "dir./sub", "a/file ", " x", "aux", "x/PRN.txt", "NuL.js",
                     "com1.ext", "LONGFI~1.TXT", "LPT9", "com¹.log", "Aux .md", "CON/data", "x/conin$", "CONOUT$.xml",
                     "a／b", "Ｃ：/file", "．hidden", "dir/\ud800", "hello\nfile", "a\u202eb", "x\u200b",
                     "x\u2028y", "a"*241, "文"*86):
            with self.subTest(path=path):
                self.reject({path: PAIR})

    def test_collisions_in_either_order(self):
        for first, second in (("src", "src/a"), ("SRC", "src/b"), ("Src/a", "src/b"),
                              ("x/one", "x/ONE"), ("x/é", "x/e\u0301"), ("ß", "ss"),
                              ("Ａ/f", "A/g"), ("Å/f", "A\u030a/b")):
            with self.subTest(first=first, second=second):
                self.reject({first: PAIR, second: PAIR})
                self.reject({second: PAIR, first: PAIR})
