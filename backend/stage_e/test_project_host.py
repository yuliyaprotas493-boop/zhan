"""Real project copies, Rust, GenOrg and SQLite. Synthetic host grants and review fixtures."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import Refusal, digest
from .project_host import ProjectHost
from .test_batch3_core import Flow as _Helpers


def checksum(value):
    return sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


class Project(TestCase):
    store = _Helpers.store
    record = _Helpers.record
    resolve = _Helpers.resolve
    appoint = _Helpers.appoint
    fixture_review = _Helpers.fixture_review
    def raw(self):
        return list(self.core.root.glob("units/*/runtime/receipts/*.json"))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.refs = self.root / "records"
        self.refs.mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        self.allowed = set()
        self.lead = None
        self.family = "fixture"
        self.signed = False
        self.index = self.source({"index":True})

    def source(self, obj):
        ref = self.store("source", dict(text=json.dumps(obj, sort_keys=True)))
        self.allowed.add(ref)
        return ref

    def material(self, path, data):
        raw = data if isinstance(data, bytes) else data.encode()
        (self.project / path).write_bytes(raw)
        return self.source(dict(path=path, sha256=checksum(raw)))

    def policy(self, key, binding):
        meta = {r:dict(version=1, required=True, origin="explicit", trust="owner", domain="project",
                       digest=digest(self.resolve(r)), expires=4000000000, conflict=False, ancestors=[])
                for r in self.per_unit[key["unit_id"]] if r in self.allowed}
        return dict(key=key, binding=binding, epoch=1, runtime_id=key["invocation_id"], model_id="rust",
                    expires=4000000000, sources=meta)

    def open(self, width=2):
        self.core = ProjectHost(self.root / "work", project=self.project, org_id="org", project_id="p",
            authorize_plan=lambda scope, ref: ref == self.ref, parallelism=width,
            authorize=lambda role, m: m["key"]["project_id"] == "p" and m["key"]["org_id"] == "org",
            store=self.store, resolve=self.resolve, policy=self.policy, family=lambda model: "rust",
            authenticate=lambda kind, ref, key, obj: self.record(ref) == [kind, obj],
            step_cap=100, appoint=self.appoint, current=lambda lease: True,
            review_for=lambda k,b: self.fixture_review(k,b) if self.signed else None,
            cancelled=lambda t: False, release_temp=lambda *args: True)
        self.addCleanup(self.core.close)
        self.db = self.core.ports["C"].target.registry("org")
        self.wb = self.core.workbench

    def submit(self, jobs, width=2):
        self.per_unit = {f"file-{i+1}":j["sources"] for i,j in enumerate(jobs)}
        self.per_unit["index"] = [self.index]
        self.ref = self.store("plan", dict(objective="处理项目资料", org_id="org", project_id="p",
                                          policy_version=1, jobs=jobs, index_ref=self.index))
        self.open(width)
        view = self.core.submit(self.ref, request_id="order-1")
        self.gid = view["id"]
        self.files = self.wb.gdir(self.gid) / "files" / "work" / self.gid
        return self.wb.meta(self.gid)

    def hash_jobs(self, n, size=10):
        result = []
        for i in range(n):
            data = bytes([65+i])*size
            ref = self.material(f"input-{i}", data)
            result.append(dict(op="hash", sources=[ref], output=f"hash/{i}.json",
                               expected_sha256=checksum(json.dumps(checksum(data)))))
        return result

    def test_mixed(self):
        a = self.material("one.txt", "hello world")
        b = self.material("two.txt", "second")
        stats = dict(bytes=11, chars=11, lines=1, words=2)
        jobs = self.hash_jobs(1) + [
            dict(op="replace", sources=[a], output="one.txt", old="world", new="team",
                 expected_sha256=checksum("hello team")),
            dict(op="concat", sources=[b,a], output="all.txt", expected_sha256=checksum("second\nhello world")),
            dict(op="stats", sources=[a], output="stats.json", expected_sha256=checksum(json.dumps(stats,indent=1)))]
        m = self.submit(jobs, 4)
        self.assertEqual(m["status"], "awaiting_review", (m["log"],m["receipts"]))
        self.assertEqual((self.project / "one.txt").read_text(), "hello world")
        self.assertEqual((self.files / "one.txt").read_text(), "hello team")
        self.assertEqual((self.files / "all.txt").read_text(), "second\nhello world")
        self.assertEqual(len(self.raw()), 4)
        self.signed = True
        self.open(4)
        self.core.advance(self.gid)
        m = self.wb.meta(self.gid)
        self.assertEqual(m["status"], "completed", (m["log"],m["receipts"]))
        self.assertEqual(json.loads((self.files / "manifest.json").read_text()),
                         {j["output"]:j["expected_sha256"] for j in jobs})
        self.assertEqual(self.core.submit(self.ref, request_id="order-1")["id"], self.gid)
        self.assertEqual(len(self.raw()), 5)

    def test_no_project_read_before_grant(self):
        from unittest.mock import patch
        job = self.hash_jobs(1)
        self.allowed.clear()
        with patch("stage_e.project_jobs.read_source", side_effect=AssertionError) as read:
            m = self.submit(job)
        read.assert_not_called()
        self.assertNotEqual(m["status"], "completed")
        self.assertFalse(self.raw())

    def test_changed_source(self):
        jobs = self.hash_jobs(1)
        (self.project / "input-0").write_text("changed")
        m = self.submit(jobs)
        self.assertEqual(m["status"], "blocked", m["receipts"])
        self.assertFalse(self.raw())

    def test_symlink(self):
        jobs = self.hash_jobs(1)
        item = self.project / "input-0"
        item.rename(self.root / "outside")
        item.symlink_to(self.root / "outside")
        self.assertEqual(self.submit(jobs)["status"], "blocked")
        self.assertFalse(self.raw())

    def test_ambiguous_patch(self):
        ref = self.material("x", "foo foo")
        job = dict(op="replace", sources=[ref], output="x", old="foo", new="bar",
                   expected_sha256=checksum("bar bar"))
        self.assertEqual(self.submit([job])["status"], "blocked")
        self.assertFalse(self.raw())

    def test_invalid_writes(self):
        jobs = self.hash_jobs(2)
        for out in ("../x", "/x", ".git/HEAD", "hash/0.json", "hash", "hash/0.json/x"):
            jobs[1]["output"] = out
            with self.assertRaises(Refusal):
                self.submit(jobs)
            self.assertFalse(self.raw())

    def test_authorized_width(self):
        m = self.submit(self.hash_jobs(16), 16)
        self.assertEqual(m["status"], "awaiting_review", m["log"])
        self.assertEqual(m["kernelPlan"]["execution"]["maxParallel"], 16)
        self.assertEqual(len(self.raw()), 16)
        self.assertEqual(len({r["member_id"] for r in m["delegation"]["history"]}), 16)
        self.assertTrue(all(r["workerRelease"] == "reclaimed" for r in m["delegation"]["history"]))
        self.assertFalse((self.files / "manifest.json").exists())


del _Helpers
