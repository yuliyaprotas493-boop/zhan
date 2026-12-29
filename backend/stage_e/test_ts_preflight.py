"""Offline fixtures. These tests never run a submitted project or a model."""
from contextlib import chdir
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from . import ts_preflight as preflight


class AvailabilityTests(TestCase):
    def test_no_tool_no_success(self):
        for files in ({"notes.md": "a"}, {"app.ts": "const ok = true"}):
            with mock.patch.object(shutil, "which", return_value=None):
                report = preflight.check(files)
            self.assertEqual(report["status"], "unavailable")
            self.assertEqual(report["diagnostics"], [])

    def test_timeout_and_corrupt_reply(self):
        for failure in (subprocess.TimeoutExpired("node", 1), OSError("missing")):
            with mock.patch.object(shutil, "which", return_value="/missing/node"), \
                    mock.patch.object(subprocess, "run", side_effect=failure):
                self.assertEqual(preflight.check({"a.ts": ""})["status"], "unavailable")
        for raw in (b"{}", b"null", b"[{}]", b""):
            with mock.patch.object(shutil, "which", return_value="/missing/node"), \
                    mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=raw)):
                self.assertEqual(preflight.check({"a.ts": ""})["status"], "unavailable")

    def test_bounds_include_unsupported_files(self):
        for value in ({}, {"../x.ts": "x"}, {"x.ts": b"x"}, {"x.ts": "", "x.txt": "数" * 1398102},
                      {f"file{i}.tsx": "" for i in range(5)}):
            with self.assertRaises(ValueError):
                preflight.check(value)


class CompilerTests(TestCase):
    def test_real_syntax_errors_and_repeatable_order(self):
        files = {"z.ts": "const z = ;", "a.tsx": "export const x = <div />;\n}",
                 "b.js": "const a: number = 2;", "c.jsx": "const z=; const q=;"}
        reply = preflight.check(files)
        self.assertEqual(reply["status"], "invalid")
        self.assertEqual(reply, preflight.check(dict(reversed(files.items()))))
        self.assertEqual([d["code"] for d in reply["diagnostics"]], ["TS1128", "TS8010", "TS1109", "TS1109"])
        self.assertEqual(reply["diagnostics"][0], dict(path="a.tsx", line=2, column=1, code="TS1128",
                                                       message="Declaration or statement expected."))
        self.assertIn("a.tsx:2:1 TS1128", reply["feedback"])
        self.assertLessEqual(len(reply["feedback"]), 640)

    def test_duplicate_const_and_legal_shadowing(self):
        for ext in (".ts", ".jsx"):
            result = preflight.check({"panel" + ext: "function f() {\n const x = 1;\n const x = 2;\n}"})
            self.assertEqual([(d["line"], d["code"]) for d in result["diagnostics"]], [(2, "TS2451"), (3, "TS2451")])
        result = preflight.check({"a.ts": "const x = 2; { const x = 3; }",
                                  "b.ts": "const x = 1;", "c.jsx": "const v = <label/>;"})
        self.assertEqual(result["status"], "clean")

    def test_no_typecheck_project_resolution_or_execution(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            marker = root/"called"
            side_effect = f'require("fs").writeFileSync("{marker}", "executed")'
            (root/"inject.cjs").write_text(side_effect)
            (root/"tsconfig.json").write_text('{"compilerOptions":{"plugins":[{"name":"./inject.cjs"}]}}')
            (root/"broken.ts").write_text("}}")
            with mock.patch.dict(os.environ, {"NODE_OPTIONS": "--require=" + str(root/"inject.cjs")}), \
                    chdir(root):
                report = preflight.check({"demo.ts": 'import "./broken"; const x: number = "x";',
                                          "demo.js": side_effect, "tsconfig.json": "not valid JSON"})
            self.assertEqual(report["status"], "clean")
            self.assertIn("2/3", report["feedback"])
            self.assertFalse(marker.exists())

    def test_wrong_compiler_is_unavailable(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            helper = root/"backend/stage_e/ts_preflight.cjs"
            helper.parent.mkdir(parents=True)
            shutil.copyfile(preflight._HELPER, helper)
            compiler = root/"node_modules/typescript/lib/typescript.js"
            compiler.parent.mkdir(parents=True)
            marker = root/"called"
            shutil.copyfile(preflight._HELPER.parents[2]/"node_modules/typescript/lib/typescript.js", compiler)
            with mock.patch.object(preflight, "_HELPER", helper):
                files = {"a.ts": ""}
                self.assertEqual(preflight.check_cached(files)["status"], "clean")
                compiler.write_text(f'require("fs").writeFileSync("{marker}", "executed")')
                self.assertEqual(preflight.check_cached(files)["status"], "unavailable")
                self.assertEqual(preflight.check(files)["status"], "unavailable")
            self.assertFalse(marker.exists())


class CachedTests(TestCase):
    def setUp(self):
        # Metadata fixtures only. No substitute runtime or compiler is executed.
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.node = root/"node"
        self.helper = root/"backend/stage_e/ts_preflight.cjs"
        self.compiler = root/"node_modules/typescript/lib/typescript.js"
        for tool in (self.node, self.helper, self.compiler):
            tool.parent.mkdir(parents=True, exist_ok=True)
            tool.write_bytes(b"first")
        self.enterContext(mock.patch.object(preflight, "_HELPER", self.helper))
        self.which = self.enterContext(mock.patch.object(shutil, "which", return_value=str(self.node)))
        self.run = self.enterContext(mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=b"[]")))
        self.files = {"private/path.ts": "const unpublished = 1;", "notes.txt": "private note"}

    def test_only_bounded_digests_and_no_reused_report(self):
        first = preflight.check_cached(self.files)
        first["diagnostics"].append("another value")
        first["status"] = "invalid"
        again = preflight.check_cached(dict(reversed(self.files.items())))
        self.assertEqual(again["status"], "clean")
        self.assertIn("1/2", again["feedback"])
        self.assertEqual(again["diagnostics"], [])
        self.run.assert_called_once()
        self.assertEqual(again, preflight.check(self.files))
        for i in range(5):
            preflight.check_cached({"private/path.ts": f"const secret = {i};"})
        self.assertEqual(len(preflight._successes), 4)
        for key in [preflight._environment, *preflight._successes]:
            self.assertIs(type(key), bytes)
            self.assertEqual(len(key), 32)
        preflight.check_cached(self.files)
        self.assertEqual(self.run.call_count, 8)
        with self.assertRaises(ValueError):
            preflight.check_cached({"../private/path.ts": "invalid"})

    def test_errors_never_cached(self):
        row = b'[{"index":0,"code":"TS1128","line":1,"column":2,"message":"private detail"}]'
        self.run.side_effect = [subprocess.TimeoutExpired("node", 20), mock.Mock(stdout=b"null"),
                                mock.Mock(stdout=row), mock.Mock(stdout=row), mock.Mock(stdout=b"[]")]
        for state in ("unavailable", "unavailable", "invalid", "invalid", "clean", "clean"):
            self.assertEqual(preflight.check_cached(self.files)["status"], state)
            if state != "clean":
                self.assertFalse(preflight._successes)
        self.assertEqual(self.run.call_count, 5)

    def test_tool_replacement_environment_and_missing_node(self):
        preflight.check_cached(self.files)
        for count, tool in enumerate((self.node, self.helper, self.compiler), 2):
            prior = tool.stat()
            replacement = tool.with_suffix(".new")
            replacement.write_bytes(b"other")
            os.utime(replacement, ns=(prior.st_atime_ns, prior.st_mtime_ns))
            replacement.replace(tool)
            preflight.check_cached(self.files)
            self.assertEqual(self.run.call_count, count)
        with mock.patch.dict(os.environ, {"PATH": "/different/trusted/tools"}):
            preflight.check_cached(self.files)
        preflight.check_cached(self.files)
        self.assertEqual(self.run.call_count, 6)
        self.which.return_value = None
        self.assertEqual(preflight.check_cached(self.files)["status"], "unavailable")
        self.which.return_value = str(self.node)
        preflight.check_cached(self.files)
        self.assertEqual(self.run.call_count, 7)

    def test_change_during_run_does_not_seed_cache(self):
        def changing(*args, **kwargs):
            self.helper.write_bytes(b"changed helper")
            return mock.Mock(stdout=b"[]")
        self.run.side_effect = changing
        preflight.check_cached(self.files)
        self.assertFalse(preflight._successes)
