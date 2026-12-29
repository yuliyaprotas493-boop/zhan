"""Native integration tests for the path-free, whole-batch author."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import text_editor
from .text_editor import revise


_CRATE = Path(__file__).resolve().parents[1] / "text-editor-rust"
_BINARY = _CRATE / "target/release/zhan-text-edit"
_MAX = 2 * 1024 * 1024


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["cargo", "build", "--release", "--frozen", "-j1", "--target-dir", "target"],
                       cwd=_CRATE, check=True, timeout=120)

    def test_single_process_full_copy(self):
        originals = {
            "子目录/说明.MD": "\ufeff猫猫猫\r\n猫猫\n".encode(),
            "s.rSt": b"\tkeep both\r\n\n",
            "docs/空.mArkDown": b"",
            "a.JSON": '{"k":"猫猫"}'.encode(),
            "b.txt": "猫猫".encode(),
        }
        previous = originals.copy()
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch:
            result = revise(_BINARY, "猫猫", "猫猫!", originals)
        self.assertEqual(previous, originals)
        self.assertEqual(list(result), list(originals))
        self.assertEqual(result, {
            **originals,
            "子目录/说明.MD": "\ufeff猫猫!猫\r\n猫猫!\n".encode(),
            "a.JSON": '{"k":"猫猫!"}'.encode(),
            "b.txt": "猫猫!".encode(),
        })
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0], [_BINARY])
        self.assertEqual(launch.call_args.kwargs["env"], {})

    def test_metacharacters_are_data(self):
        old, new = ".*(a)[b]?", "$(printf TEST)/../&$1"
        source = {"n.txt": f"-{old}-{old}-ab".encode()}
        self.assertEqual(revise(_BINARY, old, new, source), {"n.txt": f"-{new}-{new}-ab".encode()})

    def test_term_limits(self):
        old, new = "🦊" * 96, "e\u0301" * 48
        self.assertEqual(revise(_BINARY, old, new, {"a.md": old.encode()}), {"a.md": new.encode()})
        for invalid in (None, 1, "", "b", "a" * 97, " a", "a ", "a\r", "a\x01b", "a\u200db",
                        "a\ud800", "a\u2028b", "a\u2029b", "a「", 'a"', "a\\b", "a”"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                revise(_BINARY, "b", invalid, {"a.md": b"b"})

    def test_file_and_match_limits(self):
        originals = {f"{i}.txt": b"aa" * 1024 if i < 4 else b"" for i in range(99)}
        result = revise(_BINARY, "aa", "x", originals)
        self.assertEqual(len(result), 99)
        self.assertEqual(sum(len(s) for s in result.values()), 4096)
        for source in (originals | {"extra.txt": b""}, originals | {"3.txt": b"aa" * 1025},
                       {f"{i}.md": b"aa" for i in range(5)}, {"f.txt": b"a"}):
            with self.assertRaises(ValueError):
                revise(_BINARY, "aa", "x", source)

    def test_bytes_before_and_after(self):
        full = b"b" * _MAX
        source = {"1.txt": b"a" + full[3:], "2.txt": full}
        self.assertEqual(revise(_BINARY, "a", "树", source), {"1.txt": "树".encode() + full[3:], "2.txt": full})
        for old, new, files in [
            ("ab", "c", {"a.md": b"a" + full}),
            ("ab", "c", {"a.md": b"a" + full[1:], "b.md": full, "c.md": b"x"}),
            ("a", "树", {"a.md": b"a" + full[2:]}),
            ("a", "树", source | {"3.txt": b"x"}),
        ]:
            with self.assertRaises(ValueError):
                revise(_BINARY, old, new, files)

    def test_bad_batch_never_launched(self):
        with patch.object(subprocess, "Popen") as launch:
            for item in (None, {}, [], {1: b"a"}, {"../x.txt": b"a"}, {"/x.txt": b"a"},
                         {"x.sh": b"a"}, {"x.txt": "a"}, {"x.txt": b"a", "X.txt": b"a"},
                         {"x.md": b"a", "x.md/f.md": b"a"}, {"x.md": b"a", "t.txt": b"\xff"},
                         {"x.txt": b"a\0"}, {"x.txt": b"a\r"}):
                with self.subTest(item=item), self.assertRaises(ValueError):
                    revise(_BINARY, "a", "b", item)
            launch.assert_not_called()

    def test_no_fallback_on_failure(self):
        originals = {"x.txt": b"a", "y.md": b"y"}
        valid = b"ZTR1\0\0\0\x02\0\0\0\x01b\0\0\0\x01y"
        with TemporaryDirectory() as directory:
            binary = Path(directory) / "worker"
            with self.assertRaises(ValueError):
                revise(binary, "a", "b", originals)
            for reply, status in [
                (valid, 1), (valid[:9], 0), (valid + b"!", 0),
                (valid[:-1] + b"z", 0), (valid.replace(b"b", b"x"), 0),
                (b"FAIL" + valid[4:], 0), (valid.replace(b"\x01", b"\xff"), 0),
            ]:
                binary.write_text(f"#!{sys.executable} -I\nimport sys\nsys.stdin.buffer.read()\n"
                                  f"sys.stdout.buffer.write({reply!r})\nsys.exit({status})\n")
                binary.chmod(0o700)
                with self.subTest(reply=reply), self.assertRaises(ValueError):
                    revise(binary, "a", "b", originals)
            binary.write_text(f"#!{sys.executable} -I\nimport time\ntime.sleep(30)\n")
            with patch.object(text_editor, "_TIMEOUT", 0.1), self.assertRaises(ValueError):
                revise(binary, "a", "b", {"1.txt": b"a" + b"x" * (_MAX - 1)})
        self.assertEqual(originals, {"x.txt": b"a", "y.md": b"y"})


if __name__ == "__main__":
    unittest.main()
