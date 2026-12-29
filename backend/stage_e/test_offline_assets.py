"""Small fixture files only. Real fixed-release replay is documented separately."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from . import offline_assets as assets


class AssetsTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "engine"
        self.bin = self.root / "bin"
        self.bin.mkdir(parents=True)
        self.binary = self.root / assets.BINARY
        self.model = self.root / assets.MODEL
        files = {}
        for name in assets.FILES:
            content = name.encode()
            (self.root / name).write_bytes(content)
            files[name] = sha256(content).hexdigest()
        self.binary.chmod(0o500)
        self.enterContext(mock.patch.object(assets, "FILES", files))
        self.enterContext(mock.patch.object(assets, "MODEL_BYTES", self.model.stat().st_size))
        self.enterContext(mock.patch.object(assets, "_pins", {}))

    def reject(self):
        with self.assertRaises(ValueError):
            assets.verify(self.root)

    def test_full_then_quick_check_and_same_size_model_change(self):
        with mock.patch.object(assets, "file_digest", wraps=assets.file_digest) as digest:
            first = assets.verify(self.root)
            self.assertEqual(first, dict(binary=str(self.binary), model=str(self.model),
                                         fingerprint=assets.FINGERPRINT))
            self.assertEqual(assets.verify(self.root), first)
            self.assertEqual(digest.call_count, len(assets.FILES))
        original = self.model.stat()
        self.model.write_bytes(b"x" * original.st_size)
        os.utime(self.model, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.reject()

    def test_reject_content_before_pin(self):
        for path in (self.binary, self.model, self.bin / "libggml.so.1", self.root / "LICENSE"):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.chmod(0o700)
                path.write_bytes(b"x" * len(original))
                self.reject()
                path.write_bytes(original)
        self.binary.chmod(0o400)
        self.reject()

    def test_extra_library_and_missing_file(self):
        for parent in (self.root, self.bin):
            extra = parent / "libggml-cpu-extra.so"
            extra.touch()
            self.reject()
            extra.unlink()
        self.model.unlink()
        self.reject()

    def test_links(self):
        alias = self.root.parent / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(ValueError):
            assets.verify(alias)
        other = self.root.parent / "source"
        os.link(self.model, other)
        self.reject()
        self.model.unlink()
        self.model.symlink_to(other)
        self.reject()

    def test_replacement_even_with_original_bytes(self):
        assets.verify(self.root)
        clone = self.root.parent / "clone"
        shutil.copytree(self.bin, clone)
        self.bin.rename(self.root.parent / "previous")
        clone.rename(self.bin)
        self.reject()

    def test_prepare_requires_explicit_choice_and_new_directory(self):
        script = Path(__file__).resolve().parents[2] / "docs/batch3/round22-engine/prepare.py"
        new = self.root.parent / "new"
        for output, args in [(new, []), (new, ["--archive", self.model]),
                             (new, ["--archive", self.model, "--model", self.model]),
                             (self.root, ["--archive", self.model, "--model", self.model])]:
            result = subprocess.run([sys.executable, "-IB", script, "--output", output, *args],
                                    capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse(new.exists())
        assets.verify(self.root)

    def coder_fixture(self):
        weight = b"other fixture model"
        license_text = b"other fixture license"
        manifest = dict(assets.FILES)
        manifest[assets.MODEL] = sha256(weight).hexdigest()
        manifest["QWEN-LICENSE"] = sha256(license_text).hexdigest()
        self.enterContext(mock.patch.object(assets, "CODER_FILES", manifest))
        self.enterContext(mock.patch.object(assets, "CODER_MODEL_BYTES", len(weight)))
        return weight, license_text

    def test_coder_and_default_can_coexist_without_sharing_pins(self):
        weight, license_text = self.coder_fixture()
        coder = self.root.parent / "code-engine"
        shutil.copytree(self.root, coder)
        (coder / assets.MODEL).write_bytes(weight)
        (coder / "QWEN-LICENSE").write_bytes(license_text)
        original = assets.verify(self.root)
        with mock.patch.object(assets, "file_digest", wraps=assets.file_digest) as digest:
            other = assets.verify(coder)
            self.assertEqual(other["fingerprint"], assets.CODER_FINGERPRINT)
            self.assertEqual(assets.verify(coder), other)
            self.assertEqual(digest.call_count, 23)
        self.assertEqual(assets.verify(self.root), original)
        self.assertEqual(original["fingerprint"], assets.FINGERPRINT)
        # An otherwise valid engine substituted at a pinned path needs a restart.
        self.model.write_bytes(weight)
        (self.root / "QWEN-LICENSE").write_bytes(license_text)
        self.reject()

    def test_wrong_license_or_same_length_weight_rejected_before_pin(self):
        weight, license_text = self.coder_fixture()
        self.model.write_bytes(weight)
        self.reject()
        (self.root / "QWEN-LICENSE").write_bytes(license_text)
        self.model.write_bytes(assets.MODEL.encode())
        self.reject()
        self.model.write_bytes(weight[::-1])
        self.reject()
        self.model.write_bytes(weight)
        self.assertEqual(assets.verify(self.root)["fingerprint"], assets.CODER_FINGERPRINT)
        (self.root / "QWEN-LICENSE").write_bytes(license_text[::-1])
        self.reject()


class OfficialManifests(TestCase):
    def test_locked_manifests_and_bundled_licenses(self):
        self.assertEqual(assets.MODEL_NAMES, {
            "225794cf9ed2f24457896638ef6d3f7ba450aba760e6326dced9e5be26a05eb3": "Qwen3-4B-Q4_K_M",
            "5cb44080f1c8ff4203cf5ee28001121884a475778a9c9b6fd6074042db1b21d7": "Qwen2.5-Coder-7B-Instruct-Q4_K_M",
        })
        self.assertEqual(len(assets.FILES), 23)
        self.assertEqual(set(assets.FILES), set(assets.CODER_FILES))
        self.assertEqual({k for k in assets.FILES if assets.FILES[k] != assets.CODER_FILES[k]},
                         {assets.MODEL, "QWEN-LICENSE"})
        base = Path(__file__).resolve().parents[2] / "docs/batch3/round22-engine"
        for name, manifest in (("QWEN-LICENSE", assets.FILES), ("QWEN-CODER-LICENSE", assets.CODER_FILES)):
            self.assertEqual(sha256((base / name).read_bytes()).hexdigest(), manifest["QWEN-LICENSE"])
