"""Package checks require an explicit trusted launch, exact contents and no hidden write roots."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from .trial import TrialSeal
from .verify import verify


class TrustedTrial(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        exes = ["core", "kernel", "runtime"]
        files = {}
        for name in ["start.py", "dist-stage-e-genui/stage-e-genui.html", "backend/stage_e/project_server.py", *exes]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            if name in exes:
                path.chmod(0o700)
            files[name] = sha256(path.read_bytes()).hexdigest()
        self.manifest = self.root / "manifest.json"
        self.raw = json.dumps(dict(revision="a"*40, sha256=files, binaries=exes)).encode()
        self.manifest.write_bytes(self.raw)
        self.seal = TrialSeal(self.root, self.raw)
        self.spec = {"repo": str(self.root), "allowed_write_roots": ["."]}

    def test_missing_git_is_not_release_authority(self):
        spec = dict(self.spec, trial=self.seal.identity())
        self.assertIn("authorization_boundary", verify(spec)["failing"])
        self.assertEqual(verify(self.spec, trial=self.seal)["verdict"], "PASS")

    def test_new_build_cannot_use_a_previous_verdict(self):
        report = verify(self.spec, trial=self.seal)
        self.assertTrue(self.seal.matches(report))
        raw = self.raw.replace(b"a"*40, b"b"*40)
        self.manifest.write_bytes(raw)
        self.assertFalse(self.seal.intact())
        self.assertFalse(TrialSeal(self.root, raw).matches(report))

    def test_mutation_between_measurements(self):
        self.spec["commands"] = [dict(argv=[sys.executable, "-I", "-B", "-c",
                                           "open('start.py','w').write('changed')"])]
        self.assertEqual(verify(self.spec, trial=self.seal)["failing"], ["authorization_boundary"])

    def test_transient_file_still_invalidates_snapshot(self):
        (self.root/"extra").touch()
        (self.root/"extra").unlink()
        self.assertFalse(self.seal.intact())
        self.assertEqual(verify(self.spec, trial=self.seal)["verdict"], "FAIL")

    def test_unlisted_files_directories_and_links(self):
        for name, op in [("hidden", lambda p: p.touch()), ("empty", lambda p: p.mkdir()),
                         ("linked", lambda p: p.symlink_to(self.root/"start.py")),
                         ("dir", lambda p: p.symlink_to(self.root/"dist-stage-e-genui")),
                         ("hard", lambda p: os.link(self.root/"core", p))]:
            with self.subTest(name=name):
                path = self.root/name
                op(path)
                with self.assertRaises(ValueError):
                    TrialSeal(self.root, self.raw)
                if path.is_symlink() or path.is_file():
                    path.unlink()
                else:
                    path.rmdir()

    def test_edited_manifest_or_binary_cannot_be_reloaded(self):
        self.manifest.write_bytes(self.raw + b' ')
        with self.assertRaises(ValueError):
            TrialSeal(self.root, self.raw)
        self.manifest.write_bytes(self.raw)
        (self.root/"runtime").write_text("changed")
        with self.assertRaises(ValueError):
            TrialSeal(self.root, self.raw)
