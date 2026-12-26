"""Reference differential checks and deliberately changed host inputs."""
import io
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from genorg import org_base
from miniswe_adapter import host_acceptance as host
from performance import artifact_walk, host_walk
from performance.fd_pair import fd_pair
from performance.indent_store import StateJson
from stage_e.evidence_progress import candidate_revision
from stage_g import scan
from stage_g.artifacts import tree_hashes
from stage_g.org_runner import IGNORE


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "base"
        self.cand = self.root / "candidate"
        self.base.mkdir()
        self.cand.mkdir()
        self.ratchet = self.root / "ratchet.json"
        self.ratchet.write_text(json.dumps({"legacy_ceilings": {"old": {"lines": 1, "bytes": 20}}}))


class Host(Temp):
    def same(self):
        self.assertEqual(host._files(self.cand), host_walk.inventory(self.cand))
        self.assertEqual(candidate_revision(self.cand), host_walk.revision(self.cand))
        self.assertEqual(list(tree_hashes(self.cand).items()), list(artifact_walk.hashes(self.cand).items()))
        reference = scan.review_material(self.base, self.cand, True)
        with patch.object(scan, "tree_hashes", artifact_walk.hashes):
            self.assertEqual(reference, scan.review_material(self.base, self.cand, True))

    def test_different_skip_rules_links_and_path_order(self):
        self.same()
        files = ("a/β", "a.txt", "a/1", "a/2", "a#c", "a-b", ".pyc", "dir.pyc/in",
                 "x.pyc", "a/x.pyo", "a/.pyo", ".stage_e_logs/t", "t/.stage_e_host_checks/b",
                 "d/.git/f", "node_modules/x", "target/x", "a/.pytest_cache/x",
                 "__pycache__/x", "数据/🍵", "xyz/a/b", "🪴", "a/space and\nnewline")
        for i, name in enumerate(files):
            p = self.cand / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\x00\xff"*i)
        (self.cand/"dir").symlink_to("a")
        (self.cand/"broken").symlink_to("missing")
        (self.cand/"a"/"loop").symlink_to("..")
        (self.cand/"link").symlink_to("a/1")
        (self.cand/"ignored.pyc").symlink_to("a")
        os.mkfifo(self.cand/"special")
        self.same()

    def test_edits_renames_removal_and_large_binary(self):
        rng = random.Random(113)
        target = self.cand/"out"
        target.write_bytes(rng.randbytes(800000))
        self.same()
        for i in range(50):
            p = self.cand / str(rng.randrange(10))
            p.write_bytes(rng.randbytes(i))
            if i % 5 == 3:
                p.rename(p.with_suffix(".out"))
            if i % 5 == 4:
                p.unlink()
            self.same()

    def compare_acceptance(self, command, expected=None):
        check = [{"id": "replay", "command": command}]
        reference = host.accept(self.base, self.cand, check, self.ratchet, expected)
        with patch.object(host, "_files", host_walk.inventory), \
                patch.object(host, "candidate_revision", host_walk.revision):
            candidate = host.accept(self.base, self.cand, check, self.ratchet, expected)
        self.assertEqual(candidate, reference)
        return candidate

    def test_limits_deletion_and_original_gate(self):
        (self.base/"gone").write_bytes(b"x")
        (self.cand/"old").write_text("1\n2\n")
        (self.cand/"src").mkdir()
        (self.cand/"src"/"big.ts").write_text("a\n"*401)
        (self.cand/"file.py").write_bytes(b"z"*31000)
        result = self.compare_acceptance("true")
        self.assertFalse(result["passed"])
        self.assertEqual(result["sizeAndSafetyGate"]["deletedFiles"], ["gone"])
        self.assertEqual({r["rule"] for r in result["sizeAndSafetyGate"]["violations"]},
                         {"new_file_limit", "legacy_size_ratchet", "frontend_src_modified"})

    def test_wrong_binding_and_failing_commands(self):
        (self.cand/"a").write_bytes(b"\xff")
        self.assertTrue(self.compare_acceptance("true")["passed"])
        self.assertFalse(self.compare_acceptance("false")["passed"])
        self.assertFalse(self.compare_acceptance("true", "cr-stale")["passed"])

    def test_functional_mutation_same_size_and_restored_mtime(self):
        p = self.cand/"out"
        p.write_bytes(b"ab")
        original = p.stat()
        initial = candidate_revision(self.cand)
        calls = []

        def mutate(folder, checks):
            p.write_bytes(b"cd")
            os.utime(p, ns=(original.st_atime_ns, original.st_mtime_ns))
            calls.append(folder)
            return [dict(id="test", passed=True, outputTail="")]

        with patch.object(host, "_files", host_walk.inventory), \
                patch.object(host, "candidate_revision", host_walk.revision), \
                patch.object(host, "run_functional", mutate):
            result = host.accept(self.base, self.cand, [{}], self.ratchet, initial)
        self.assertEqual(calls, [self.cand])
        self.assertFalse(result["passed"])
        self.assertFalse(result["revisionStableDuringAcceptance"])
        self.assertFalse(result["revisionBindingOk"])

    def test_post_gate_change_still_detected(self):
        p = self.cand/"version"
        p.write_bytes(b"one")
        original = host.size_and_safety_gate

        def changed(*args):
            gate = original(*args)
            p.write_bytes(b"two")
            return gate

        with patch.object(host, "_files", host_walk.inventory), \
                patch.object(host, "candidate_revision", host_walk.revision), \
                patch.object(host, "size_and_safety_gate", changed):
            result = host.accept(self.base, self.cand, [{"id": "test", "command": "true"}], self.ratchet)
        self.assertFalse(result["passed"])
        self.assertFalse(result["revisionStableDuringAcceptance"])

    def test_no_reuse_of_forged_scan_and_io_errors(self):
        p = self.cand/"out"
        p.write_bytes(b"abcdef")
        cache = scan.CandidateScans(self.cand, controlled=True)
        cache.snapshot()
        cache.last["out"] = "forged"
        with patch.object(scan, "tree_hashes", artifact_walk.hashes):
            with self.assertRaises(RuntimeError):
                cache.verify()
        self.assertFalse(cache.controlled)
        with patch("os.read", return_value=b""):
            with self.assertRaises(OSError):
                host_walk.revision(self.cand)
        with patch("os.scandir", side_effect=PermissionError):
            for fn in (artifact_walk.hashes, host_walk.revision, host_walk.inventory):
                with self.assertRaises(PermissionError):
                    fn(self.cand)


class Copies(Temp):
    def copy(self, mode):
        return fd_pair(self.base, self.root/"left", self.root/"right", ignore=IGNORE, mode=mode)

    def test_metadata_and_distinct_inodes(self):
        for i, name in enumerate(("empty", "dir/inner", "bin", "目录/子", ".git/x", "target/out")):
            p = self.base/name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"abcd"*(i*81001))
            p.chmod(0o640 if i%2 else 0o751)
            os.utime(p, ns=(1700000000000000000, 1700000000000000101))
        (self.base/"emptydir").mkdir()
        os.link(self.base/"bin", self.base/"linked")
        os.setxattr(self.base/"bin", "user.sample", b"x")
        reference = self.root/"ref"
        shutil.copytree(self.base, reference, ignore=IGNORE)
        for mode in ("stream", "range"):
            self.copy(mode)
            roots = [self.root/"left", self.root/"right"]
            for root in roots:
                self.assertEqual(tree_hashes(root), tree_hashes(reference))
            for ref in [reference, *reference.rglob("*")]:
                paths = [p/ref.relative_to(reference) for p in (self.base, *roots)]
                self.assertEqual(len({(q.stat().st_dev, q.stat().st_ino) for q in paths}), 3)
                for q in paths[1:]:
                    self.assertEqual(q.stat().st_mode, ref.stat().st_mode)
                    self.assertEqual(q.stat().st_mtime_ns, ref.stat().st_mtime_ns)
                    self.assertEqual(os.listxattr(q), os.listxattr(ref))
                    if ref.is_file():
                        self.assertEqual(q.read_bytes(), ref.read_bytes())
            (roots[0]/"bin").write_bytes(b"changed")
            self.assertEqual((roots[0]/"linked").read_bytes(), (self.base/"bin").read_bytes())
            self.assertEqual(os.getxattr(roots[1]/"bin", "user.sample"), b"x")
            for root in roots:
                shutil.rmtree(root)

    def test_bound_parallel_writer_and_cleanup(self):
        import threading
        for i in range(12):
            d = self.base/str(i)
            d.mkdir()
            (d/"d").write_bytes(bytes([i])*i)
        roots = [self.root/"left", self.root/"right"]
        start = set(threading.enumerate())
        for workers in (2, 4):
            info = fd_pair(self.base, *roots, ignore=IGNORE, workers=workers)
            self.assertEqual(info, dict(directories=13, files=12, source_bytes=66))
            for root in roots:
                self.assertEqual(tree_hashes(self.base), tree_hashes(root))
                shutil.rmtree(root)
            with patch("os.write", side_effect=OSError), self.assertRaises(OSError):
                fd_pair(self.base, *roots, ignore=IGNORE, workers=workers)
            self.assertTrue(all(not p.exists() for p in roots))
            self.assertFalse(set(threading.enumerate())-start)

    def test_cleanup_after_failure_and_invalid_layout(self):
        source = self.base/"x"
        source.write_bytes(b"data")
        for mode, fn in [("stream", "os.write"), ("range", "os.copy_file_range")]:
            with patch(fn, return_value=0), self.assertRaises(OSError):
                self.copy(mode)
            for n in ("left", "right"):
                self.assertFalse((self.root/n).exists())
        with self.assertRaises(ValueError):
            fd_pair(self.base, self.base/"a", self.base/"b", ignore=IGNORE)
        (self.base/"link").symlink_to("x")
        with self.assertRaises(ValueError):
            self.copy("stream")
        (self.root/"right").mkdir()
        with self.assertRaises(FileExistsError):
            self.copy("stream")
        self.assertTrue((self.root/"right").is_dir())
        self.assertFalse((self.root/"left").exists())
        self.assertEqual(source.read_bytes(), b"data")


class Encoder(Temp):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        library = Path(tmp.name).resolve()/"indent.so"
        subprocess.run(["rustc", "--edition=2021", "-O", "--crate-type", "cdylib",
                        str(Path(__file__).with_name("indent.rs")), "-o", str(library)], check=True)
        cls.fmt = StateJson(library)

    def test_exact_encoding_and_bounded_fallback(self):
        rng = random.Random(221)
        options = dict(ensure_ascii=False, indent=1, sort_keys=True)
        tokens = ["[]{}:,", '"', "\\\\", "\n", "中", "🐈", "\x00", "\t", "\u2028"]
        for i in range(500):
            text = "".join(rng.choices(tokens, k=i%29))
            obj = {"id": i, text: [text, {}, [], None, False, -0.0, {"b": True}, 1e-100, 2**70]}
            buffer = io.StringIO()
            self.fmt.dump(obj, buffer, **options)
            self.assertEqual(buffer.getvalue(), json.dumps(obj, **options))
        count = self.fmt.fallbacks
        deep = []
        for _ in range(100):
            deep = [deep]
        buffer = io.StringIO()
        self.fmt.dump(deep, buffer, **options)
        self.assertEqual(self.fmt.fallbacks, count+1)
        self.assertEqual(buffer.getvalue(), json.dumps(deep, **options))

    def test_durable_records_and_failed_sync(self):
        ref, alt = org_base._Store(self.base), org_base._Store(self.cand)
        for i in range(25):
            events = [{"seq": i+1, "at": 1234.5, "kind": "new"}]
            for store in (ref, alt):
                with store.locked(), patch.object(org_base, "json", self.fmt if store is alt else json):
                    doc = store.load()
                    doc["board"].append({"text": "b[]", "n": i})
                    store.save(doc, events)
            self.assertEqual(ref.state.read_bytes(), alt.state.read_bytes())
            self.assertEqual(ref.events.read_bytes(), alt.events.read_bytes())
        with alt.locked(), patch.object(org_base, "json", self.fmt), \
                patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            alt.save(alt.load(), [{"seq": 26}])
        self.assertEqual(ref.state.read_bytes(), alt.state.read_bytes())
        self.assertEqual(ref.events.read_bytes(), alt.events.read_bytes())

    def test_replace_and_event_sync_failures_match_original(self):
        for fail in ("replace", "event"):
            originals = org_base._Store(self.base/fail), org_base._Store(self.cand/fail)
            for i, store in enumerate(originals):
                sync = os.fsync
                calls = []

                def counted(fd):
                    calls.append(fd)
                    if len(calls) == 2:
                        raise OSError("event sync")
                    sync(fd)

                fault = (patch("os.replace", side_effect=OSError("replace"))
                         if fail == "replace" else patch("os.fsync", counted))
                with store.locked(), patch.object(org_base, "json", self.fmt if i else json):
                    doc = store.load()
                    store.save(doc, [])
                    with fault, self.assertRaises(OSError):
                        store.save(doc, [{"seq": 1}])
                    self.assertEqual(store.load()["revision"], 1 if fail == "replace" else 2)
                    self.assertEqual(store.events.exists(), fail == "event")
            ref, alt = originals
            self.assertEqual(ref.state.read_bytes(), alt.state.read_bytes())
            if fail == "event":
                self.assertEqual(ref.events.read_bytes(), alt.events.read_bytes())
