"""Offline extracted-kit checks. Temporary examples and published reviewer identities only."""
import argparse
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit
from zipfile import ZipFile

from zhan_local_kit import build


class TrialInputs(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.env = dict(HOME=str(self.home), PATH="/usr/bin:/bin", TMPDIR=str(self.home), LANG="C.UTF-8")
        self.data = self.home / "trial"
        self.source = self.home / "practice"
        self.source.mkdir()
        self.cmd = [self.python, "-I", "-B", "-S", "start.py", "--port", "0"]

    def start(self, *args, cmd=None):
        proc = subprocess.Popen([*(cmd or self.cmd), *args], cwd=self.kit, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 12)[0], "启动超时")
            line = proc.stdout.readline()
            self.assertTrue(line.startswith("http://127.0.0.1:"), "未在本机启动")
            url = urlsplit(line.split()[0])
            # Wait for the event loop itself, not the earlier address announcement.
            with closing(HTTPConnection("127.0.0.1", url.port, timeout=5)) as client:
                client.request("GET", "/stage-e-genui.html")
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertTrue(response.read())
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try:
                out, err = proc.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                self.fail("未正常停机")
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("#launch=", out + err)
        return err

    def reject(self, *args, reason=None):
        result = subprocess.run([*self.cmd, *args], cwd=self.kit, env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("never-show-name", result.stderr)
        if reason:
            self.assertIn(reason, result.stderr)

    def flags(self, data):
        script = """import json, pathlib, runpy, sys
sys.path.insert(0, str(pathlib.Path('backend').absolute()))
params = runpy.run_path('start.py')['prepare'](pathlib.Path(sys.argv[1]), None)
print(json.dumps([p for p in params if p.startswith('--')]))
"""
        result = subprocess.run([self.python, "-I", "-B", "-S", "-c", script, data],
                                cwd=self.kit, env=self.env, capture_output=True, check=True, timeout=5)
        return set(json.loads(result.stdout))

    def test_private_copy_and_cold_restart(self):
        items = {"资料/一.txt": b"sample", "copy": b"sample", "empty": b"", "binary": bytes(range(256))}
        for name, value in items.items():
            file = self.source / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(value)
        before = {name: (self.source / name).stat().st_mtime_ns for name in items}
        self.start("--data", self.data, "--sample-dir", self.source)
        copies = self.data / "samples"
        for name, value in items.items():
            file, copied = self.source / name, copies / name
            self.assertEqual(file.read_bytes(), value)
            self.assertEqual(file.stat().st_mtime_ns, before[name])
            self.assertEqual(copied.read_bytes(), value)
            self.assertFalse(file.samefile(copied))
            self.assertEqual(copied.stat().st_mode & 0o077, 0)
        self.assertEqual(self.data.stat().st_mode & 0o077, 0)
        self.assertEqual(len((self.data / "trial-samples.sha256").read_bytes()), 64)
        root = self.data / "work"
        raw = (root / "order.json").read_bytes()
        record = (root / "records" / json.loads(raw)).read_bytes()
        self.assertNotIn(str(self.source).encode(), record)
        self.assertEqual(sorted(i["path"] for i in json.loads(record)[1]["inventory"]), sorted(items))
        self.source.rename(self.home / "moved")
        self.start("--data", self.data)
        self.assertEqual(raw, (root / "order.json").read_bytes())
        self.reject("--data", self.data, "--sample-dir", self.source, reason="首次")
        self.assertIn("--trial-no-signer", self.flags(self.data))
        (copies / "empty").write_bytes(b"modified")
        self.reject("--data", self.data, reason="变化")
        (copies / "empty").write_bytes(b"")
        (self.data / "trial-samples.sha256").write_bytes(b"0" * 64)
        self.reject("--data", self.data, reason="封存")

    def test_default_and_separate_reviewer(self):
        self.start()
        home = self.home / ".local/share/zhan-trial"
        self.assertEqual(len(list((home / "samples").iterdir())), 3)
        self.assertIn("--trial-no-signer", self.flags(home))
        self.start()
        (self.source / "practice").write_bytes(b"test")
        self.start("--data", self.data, "--sample-dir", self.source, "--reviewer", self.reviewer)
        self.assertNotIn("--trial-no-signer", self.flags(self.data))
        self.start("--data", self.data)
        self.reject("--data", self.data, "--reviewer", self.kit / "reviewer6.json")
        self.reject("--sample-dir", self.source, reason="显式")

    def test_prior_permissions_survive_restart(self):
        # Start an original two-order rehearsal without discussion or combined-order grants.
        self.start()
        template = self.home / ".local/share/zhan-trial"
        self.data.mkdir(mode=0o700)
        shutil.copytree(template / "samples", self.data / "samples")
        reviewer = self.data / "trial-reviewer.json"
        shutil.copyfile(template / "trial-reviewer.json", reviewer)
        cmd = [self.python, "-I", "-B", "-S", "-c",
               "import sys,runpy; sys.path.insert(0,'backend'); "
               "runpy.run_module('stage_e.project_server', run_name='__main__')"]
        work = self.data / "work"
        self.start("--workspace", work, "--organization", self.data / "organization", "--project",
                   self.data / "samples", "--reviewer", reviewer, "--manage-seats", "--duplicates",
                   "--rehearsal", "--port", "0", cmd=cmd)
        before = [(work / name).read_bytes() for name in ("order.json", "authority.json")]
        self.start("--data", self.data)
        flags = self.flags(self.data)
        self.assertTrue({"--handover-check", "--deliberations"}.isdisjoint(flags))
        self.assertEqual(before, [(work / name).read_bytes() for name in ("order.json", "authority.json")])
        self.reject("--data", self.data, "--sample-dir", self.source, reason="首次")
        (work / "REVOKED").touch()
        self.reject("--data", self.data, reason="撤回")

    def refuse_input(self, source):
        self.reject("--data", self.data, "--sample-dir", source)
        self.assertFalse(self.data.exists())
        self.assertFalse((self.home / ".local/share/zhan-trial").exists())

    def test_invalid_trees_never_fall_back(self):
        self.refuse_input(self.source)
        self.refuse_input(self.home / "absent")
        (self.source / "ordinary").write_bytes(b"ok")
        alias = self.home / "alias"
        alias.symlink_to(self.source)
        self.refuse_input(alias)
        inner = self.source / "inner"
        inner.mkdir()
        (inner / "valid").touch()
        self.refuse_input(alias / "inner")
        self.reject("--data", self.source / "new", "--sample-dir", self.source)
        self.assertFalse((self.source / "new").exists())
        self.refuse_input(self.kit)
        (self.source / ".hidden").mkdir()
        self.refuse_input(self.source)
        (self.source / ".hidden").rmdir()
        for name in (".never-show-name", "target", "__GOALID__", "node_modules", "x.pyc", "a" * 241,
                     "bad\n.txt", "bad\x7f.txt", "bad\u0085.txt", "bad\u2028.txt", "bad\u2029.txt"):
            bad = self.source / name
            bad.touch()
            self.refuse_input(self.source)
            bad.unlink()
        bad = self.source / "never-show-name"
        for make in (lambda: bad.symlink_to(inner), lambda: bad.symlink_to(inner / "valid"),
                     lambda: bad.hardlink_to(inner / "valid"), lambda: os.mkfifo(bad)):
            make()
            self.refuse_input(self.source)
            bad.unlink()

    def test_size_and_count_limits(self):
        limit = 24 << 20
        oversized = self.source / "big"
        with oversized.open("wb") as stream:
            stream.truncate(limit + 1)
        self.refuse_input(self.source)
        oversized.unlink()
        for i in range(5):
            with (self.source / str(i)).open("wb") as stream:
                stream.truncate(limit if i < 4 else 1)
        self.refuse_input(self.source)
        for i in range(100):
            (self.source / str(i)).write_bytes(b"tiny")
        self.refuse_input(self.source)
        (self.source / "99").unlink()
        self.start("--data", self.data, "--sample-dir", self.source)
        self.start("--data", self.data)
        self.assertEqual(len(list((self.data / "samples").iterdir())), 99)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--python", default="/usr/bin/python3")
    args = cli.parse_args()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        archive = root / "trial.zip"
        print("ZIP SHA-256", build(args.root, archive), flush=True)
        with ZipFile(archive) as z:
            z.extractall(root)
        TrialInputs.kit = root / "zhan-local"
        TrialInputs.python = args.python
        TrialInputs.reviewer = Path(__file__).resolve().parents[1] / "docs/batch3/round8/evidence/review/r8reviewer.json"
        unittest.main(argv=["test_zhan_trial_inputs"], verbosity=2)
