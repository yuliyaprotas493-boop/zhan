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
        self.options = {}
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
        meta = {r:dict(version=1, required=False, origin="explicit", trust="owner", domain="project",
                       digest=digest(self.resolve(r)), expires=4000000000, conflict=False, ancestors=[])
                for r in self.per_unit[key["unit_id"]] if r in self.allowed}
        controller = self.db.current_controller("p", key["goal_id"], key["unit_id"])
        return dict(key=key, binding=binding, epoch=controller["fence"], runtime_id=key["invocation_id"], model_id="rust",
                    expires=4000000000, sources=meta)

    def open(self, width=2):
        self.core = ProjectHost(self.root / "work", project=self.project, org_id="org", project_id="p",
            authorize_plan=lambda scope, ref: ref == self.ref, parallelism=width,
            authorize=lambda role, m: m["key"]["project_id"] == "p" and m["key"]["org_id"] == "org",
            store=self.store, resolve=self.resolve, policy=self.policy, family=lambda model: "rust",
            authenticate=lambda kind, ref, key, obj: self.record(ref) == [kind, obj],
            step_cap=100, appoint=self.appoint, current=lambda lease: True,
            review_for=lambda k,b: self.fixture_review(k,b) if self.signed else None,
            cancelled=lambda t: False, release_temp=lambda *args: True, **self.options)
        self.addCleanup(self.core.close)
        self.db = self.core.ports["C"].target.registry("org")
        self.wb = self.core.workbench

    def submit(self, jobs, width=2):
        self.per_unit = {f"file-{i+1}":j["sources"] for i,j in enumerate(jobs)}
        for i,job in enumerate(jobs):
            if "alternate" in job:
                self.per_unit[f"file-{i+1}"] = job["sources"] + [job["alternate"]]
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

    def alternate(self, value):
        jobs = self.hash_jobs(1)
        jobs[0].update(alternate=self.material("backup", value),
                       expected_sha256=checksum(json.dumps(checksum("correct"))))
        return jobs

    def test_limit(self):
        self.options.update(authorize_rework=lambda *args: True)
        m = self.submit(self.alternate("still wrong"))
        self.assertEqual(m["status"], "blocked", m["log"])
        self.assertEqual(len(self.raw()), 2, m["log"])
        self.assertFalse((self.files / "hash/0.json").exists())
        self.assertTrue(all(r["settled"] for r in m["delegation"]["history"]))

    def test_rework_revoked_before_second_attempt(self):
        calls = []
        def grant(*args):
            calls.append(True)
            return len(calls) == 1
        self.options.update(authorize_rework=grant)
        m = self.submit(self.alternate("correct"))
        self.assertEqual(m["status"], "blocked")
        self.assertEqual(len(self.raw()), 1)
        self.assertEqual(len(calls), 2)

    def test_plan_revoked_during_review(self):
        self.submit(self.hash_jobs(2))
        self.core.authorize_plan = lambda *args: False
        self.signed = True
        for method in (self.core.advance, self.core.handoff, self.core.view):
            with self.assertRaisesRegex(Refusal, "UNAUTHORIZED_PLAN"):
                method(self.gid)
        self.assertEqual(len(self.raw()), 2)

    def test_no_rework_grant(self):
        m = self.submit(self.alternate("correct"))
        self.assertEqual(m["status"], "blocked")
        self.assertEqual(len(self.raw()), 1)
        self.assertFalse((self.files / "hash/0.json").exists())

    def test_reviewed_experience_avoids_repeat_failure(self):
        self.options.update(authorize_rework=lambda *args: True, retain=lambda *args: True,
                            reuse=lambda *args: True)
        self.signed = True
        m = self.submit(self.alternate("correct"))
        self.assertEqual(m["status"], "completed", (m["log"], m["receipts"]))
        first, second = m["delegation"]["history"]
        self.assertEqual(first["phase"], "failed")
        self.assertEqual(first["receiver"]["runtimeStatus"], "succeeded")
        self.assertNotEqual(first["invocation_id"], second["invocation_id"])
        self.assertEqual(len(self.raw()), 2)
        exp = second["learning"]
        self.assertEqual(self.db.get_experience(exp)["status"], "candidate")
        self.assertEqual(self.db.list_experiences(self.lead, "p"), [])
        reviewer = self.db.create_member("测试审核", "review")["member_id"]
        self.db.activate_member(reviewer)
        assignment = self.db.assign_task(reviewer, "p", self.gid, authority_ref="test",
                                         unit_ref="file-1", scope=("read","review"))
        target = self.db.experience_review_target(exp)
        source = "independent-review://test/experience"
        fact = self.db.record_review(assignment["assignment_id"], project_id="p", goal_ref=self.gid,
            unit_ref="file-1", **target, verdict="accepted", source_ref=source,
            evidence=[dict(kind="review", ref=source, sha256=digest(target))])
        self.db.review_experience(exp, reviewer, decision="confirm", review_fact_id=fact["fact_id"])
        self.open()
        view = self.core.submit(self.ref, request_id="order-2")
        m = self.wb.meta(view["id"])
        self.assertEqual(m["status"], "completed", m["log"])
        row, = m["delegation"]["history"]
        self.assertEqual(self.resolve(row["bundle"]["contract_ref"])["experience"], exp)
        self.assertEqual(len(self.raw()), 3)
        self.assertEqual(len(self.db.list_experiences(self.lead, "p", include_candidates=True)), 1)

        self.signed = False
        pending = self.core.submit(self.ref, request_id="order-3")
        self.assertEqual(pending["status"], "awaiting_review")
        self.core.reuse = lambda *args: False
        self.signed = True
        self.assertEqual(self.core.advance(pending["id"])["status"], "blocked")
        self.assertEqual(len(self.raw()), 4)

    def test_duplicate_material_cannot_attest_two_paths(self):
        from .project_jobs import jobs
        entries = self.inventory(2, 2)
        entries[1].update(ref=entries[0]["ref"], sha256=entries[0]["sha256"])
        with self.assertRaisesRegex(Refusal, "INVALID_INVENTORY"):
            jobs(dict(inventory=entries, index_ref=self.index))

    def inventory(self, count, width):
        entries = []
        self.per_unit = {"index":[self.index]}
        for i in range(count):
            text = f"material {i}"
            path = f"data-{i}.txt"
            ref = self.material(path, text)
            entries.append(dict(ref=ref, path=path, sha256=checksum(text)))
            self.per_unit[f"file-{i+1}"] = [ref]
        self.ref = self.store("plan", dict(objective="项目文件校验清单", org_id="org", project_id="p",
                                          policy_version=1, inventory=entries, lanes=width, index_ref=self.index))
        self.open(width)
        return entries

    def test_inventory_and_late_review(self):
        entries = self.inventory(5, 2)
        calls = []
        def lookup(key, bundle):
            calls.append(key["unit_id"])
            if self.signed or len(self.resolve(bundle["history_ref"])["participants"]) == len(entries):
                return self.fixture_review(key, bundle)
        self.core.review_for = lookup
        view = self.core.submit(self.ref, request_id="inventory")
        gid = view["id"]
        m = self.wb.meta(gid)
        self.assertEqual(m["status"], "awaiting_review", m["log"])
        self.assertEqual(len(self.raw()), 6)
        self.assertEqual(len(m["delegation"]["stations"]), 3)
        self.assertEqual(len(calls), 6)
        self.signed = True
        self.assertEqual(self.core.advance(gid)["status"], "completed")
        self.assertEqual(len(self.raw()), 6)
        sums = self.wb.gdir(gid) / "files" / "work" / gid / "SHA256SUMS"
        self.assertEqual(sums.read_text(), "".join(i["sha256"] + "  " + i["path"] + "\n" for i in entries))

    def test_worker_history_refresh_requires_new_review(self):
        self.inventory(2, 2)
        def initial_only(key, bundle):
            if key["unit_id"] == "index" or len(self.resolve(bundle["history_ref"])["participants"]) == 2:
                return self.fixture_review(key, bundle)
        self.core.review_for = initial_only
        view = self.core.submit(self.ref, request_id="review")
        self.assertEqual(view["status"], "awaiting_review")
        gid = view["id"]
        self.assertEqual(len(self.raw()), 3)
        self.assertEqual(set(self.wb.meta(gid)["delegation"]["pending"]), {"file-1","file-2"})
        self.open()
        self.assertEqual(self.core.handoff(gid)["handoff"]["rerunCompletedUnits"], [])
        self.signed = True
        self.assertEqual(self.core.advance(gid)["status"], "completed")
        self.assertEqual(len(self.raw()), 3)

    def test_appointment_interrupted(self):
        self.inventory(2, 2)
        before = self.appoint
        calls = []
        def interrupted(ticket):
            calls.append(before(ticket))
            raise TimeoutError()
        self.appoint = interrupted
        self.open()
        view = self.core.submit(self.ref, request_id="interrupted")
        self.assertEqual(view["status"], "needs_reconcile")
        gid = view["id"]
        rec, = self.wb.meta(gid)["delegation"]["history"]
        self.assertEqual(rec["invocation_id"], calls[0].ticket.invocation_id)
        self.open()
        self.core.advance(gid)
        self.assertFalse(self.raw())
        self.assertEqual(len(calls), 1)

    def test_denied_station_releases_worker(self):
        from unittest.mock import patch
        self.inventory(2, 2)
        with patch("stage_e.org_bridge.activate", return_value=False):
            view = self.core.submit(self.ref, request_id="denied")
        self.assertEqual(view["status"], "blocked")
        rec, = self.wb.meta(view["id"])["delegation"]["history"]
        self.assertEqual(rec["workerRelease"], "reclaimed")
        self.assertFalse(self.raw())


del _Helpers
