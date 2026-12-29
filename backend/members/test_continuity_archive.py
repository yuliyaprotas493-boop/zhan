"""No real account, source or workspace. Tests use the actual C registry and roster."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from stage_e.roster import WORKERS, prepare
from .common import _json
from .constitution import OFFICE, constitution
from .continuity_archive import FILE, backup, restore
from .fixtures_c import MemberFixture
from .port import MemberPort
from .store import LeaseConflict, MemberError, NotEligible


class Archive(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.home, self.org, self.store = prepare(self.root / "work", self.root / "tree",
                                                  self.root / "private", None)
        self.archive = self.root / "archive"
        self.target = self.root / "new"
        self.file = self.archive / FILE

    def migrate(self):
        before = backup(self.home, self.archive)
        after = restore(self.archive, self.target, before["sha256"])
        self.assertEqual(before["counts"], after["counts"])
        self.assertNotEqual(after["organization"], self.org)
        home, org, store = prepare(self.root / "fresh", self.root / "tree", self.target, None)
        self.assertEqual((home, org), (self.target, after["organization"]))
        return store

    def test_cli_roundtrip_and_permissions(self):
        def cli(*args, code=0):
            result = subprocess.run([sys.executable, "-m", "members.continuity_archive", *args],
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, code, result.stderr)
            if code:
                self.assertNotIn("Traceback", result.stderr)
                return
            return json.loads(result.stdout)

        original = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        os.utime(self.store.path, (1, self.store.path.stat().st_mtime))
        saved = cli("backup", "--organization", self.home, "--to", self.archive)
        self.assertEqual(original, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()})
        self.assertEqual(saved["counts"]["members"], 26)
        self.assertEqual(saved["sha256"], sha256(self.file.read_bytes()).hexdigest())
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o400)
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o700)
        args = ("restore", "--archive", self.archive, "--to", self.target, "--sha256")
        cli(*args, "0" * 64, code=2)
        self.assertFalse(self.target.exists())
        new = cli(*args, saved["sha256"])
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o700)
        self.assertNotEqual(new["organization"], self.org)
        store = MemberPort(self.target, {}).registry(new["organization"])
        self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(constitution(store), constitution(self.store))
        with self.assertRaises(Refusal):
            prepare(self.root / "work", self.root / "tree", self.target, {"org_id": self.org})

    def test_appointments_control_and_owner_are_not_transferred(self):
        db = self.store
        seat = constitution(db)["seats"][1]
        mid = seat["founder"]
        db.activate_member(mid, actor_ref="organization.owner")
        office = db.appoint(mid, seat["id"], OFFICE, authority_ref="private.authority",
                            actor_ref="organization.owner", scope=["read"])
        task = db.assign_task(mid, "project", "goal", authority_ref="private.authority", unit_ref="u")
        lease = db.acquire_control(task["assignment_id"], project_id="project", goal_ref="goal",
                                   unit_ref="u", member_id=mid, runtime_id="local", model_id="m",
                                   binding=dict(revision=1, assignment_ref="private.binding", expected_epoch=0))
        db.pause_member(WORKERS[0])
        db.retire_member(WORKERS[1])
        (self.home / "owner.json").write_text("private.owner")
        with closing(db._connect()) as conn:
            conn.execute("INSERT INTO metadata VALUES('owner', 'private.metadata')")
            conn.execute("UPDATE assignments SET status='paused' WHERE assignment_id=?", (office["assignment_id"],))
        fresh = self.migrate()
        self.assertEqual(fresh.get_member(mid)["status"], "paused")
        self.assertEqual(fresh.get_member(WORKERS[0])["status"], "paused")
        self.assertEqual(fresh.get_member(WORKERS[1])["status"], "retired")
        self.assertEqual(fresh.get_member(WORKERS[2])["status"], "active")
        self.assertIsNone(constitution(fresh)["seats"][1]["incumbent"])
        self.assertTrue(any(e["actor_ref"] == "organization.owner" for e in fresh.member_events(mid)))
        self.assertFalse((self.target / "owner.json").exists())
        self.assertNotIn("private.", self.file.read_text())
        self.assertNotIn(lease["token"], self.file.read_text())
        self.assertNotIn(db._token_hash(lease["token"]), self.file.read_text())
        for row in (task, office):
            item = fresh.get_assignment(row["assignment_id"])
            self.assertEqual((item["status"], item["scope"], item["member_id"]), ("revoked", [], mid))
        with closing(fresh._connect()) as conn:
            for table in ("leases", "lease_history", "lease_versions"):
                self.assertIsNone(conn.execute(f"SELECT 1 FROM {table}").fetchone())
        fresh.activate_member(mid)
        with self.assertRaises(NotEligible):
            fresh.acquire_control(task["assignment_id"], project_id=fresh.get_assignment(task["assignment_id"])["project_id"],
                                  goal_ref="goal", unit_ref="u", member_id=mid, runtime_id="local", model_id="m")
        with self.assertRaises(LeaseConflict):
            fresh.assert_control(lease)
        db.assert_control(lease)

    def test_evidence_experience_and_isolation_across_repeated_moves(self):
        fixture = MemberFixture()
        fixture.store = self.store
        author = fixture.member("作者", profile={"private": "private.profile"})
        reviewer = fixture.member("复核员")
        mid = author["member_id"]
        task = fixture.assignment(author)
        fact = fixture.receipt_fact(task, "evidence-a", runtime_id="runtime-a", model_id="model-v1")
        exp = self.store.propose_experience(mid, "project-a", method="先核对输入", applies_to=["validation"],
                                            conditions="结构化输入", counterexamples="", outcome="useful",
                                            evidence=fact["evidence"])
        eid = exp["experience_id"]
        review = fixture.reviewer_fact(fixture.assignment(reviewer, scope=("review",)),
                                       **self.store.experience_review_target(eid))
        self.store.review_experience(eid, reviewer["member_id"], decision="confirm",
                                     confidence_bps=7200, review_fact_id=review["fact_id"])
        new = self.migrate()
        self.assertNotIn("private.profile", self.file.read_text())
        self.assertNotIn("runtime-a", self.file.read_text())
        self.assertNotIn(fact["source_ref"], self.file.read_text())
        pid = new.get_fact(fact["fact_id"])["project_id"]
        self.assertNotEqual(pid, "project-a")
        self.assertEqual(new.history(mid, "project-a"), [])
        self.assertEqual(new.list_experiences(mid, "project-a", model_id="model-v1"), [])
        saved = new.list_experiences(mid, pid, model_id="model-v1")[0]
        self.assertEqual((saved["method"], saved["confidence_bps"], saved["status"]),
                         ("先核对输入", 7200, "confirmed"))
        self.assertEqual(saved["evidence"], new.get_fact(fact["fact_id"])["evidence"])
        self.assertEqual(new.get_fact(review["fact_id"])["member_id"], reviewer["member_id"])
        self.assertEqual(new.get_member(mid)["created_at"], self.store.get_member(mid)["created_at"])
        second = backup(self.target, self.root / "second")
        third = restore(self.root / "second", self.root / "third", second["sha256"])
        migrated = MemberPort(self.root / "third", {}).registry(third["organization"])
        self.assertEqual(migrated.get_experience(eid), saved)

    def test_local_order_after_migration_requires_new_workspace(self):
        from stage_e.local_project import open_project

        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(self.root / "spans.sqlite3"),
                                     CONSOLE_DATA_DIR=str(self.root / "data"),
                                     STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        project, old, fresh = self.root / "project", self.root / "old", self.root / "fresh"
        project.mkdir()
        (project / "document").write_text("local fixture")
        with closing(open_project(old, project, "清单", organization=self.home)) as host:
            view = host.submit_text("清单", request_id="local-one")
            self.assertEqual(view["status"], "awaiting_review")
            self.assertFalse(host.workbench.meta(view["id"])["modelCalls"])
            receipts = [r for r in self.store.history(WORKERS[0], host.scope["project_id"])
                        if r["event_type"] == "receipt"]
            self.assertEqual(len(receipts), 1)
        restored = self.migrate()
        archived = restored.get_fact(receipts[0]["fact_id"])
        self.assertEqual(archived["member_id"], WORKERS[0])
        self.assertNotEqual(archived["project_id"], receipts[0]["project_id"])
        with self.assertRaises(Refusal):
            open_project(old, project, "清单", organization=self.target)
        with closing(open_project(fresh, project, "清单", organization=self.target)) as host:
            self.assertEqual(restored.history(WORKERS[0], host.scope["project_id"]), [])
            view = host.submit_text("清单", request_id="local-two")
            self.assertEqual(view["status"], "awaiting_review")
            self.assertFalse(host.workbench.meta(view["id"])["modelCalls"])
            self.assertEqual(restored.get_fact(receipts[0]["fact_id"]), archived)
        with closing(open_project(old, project, "清单", organization=self.home)) as host:
            self.assertEqual(host.scope["org_id"], self.org)
            self.assertEqual(self.store.get_fact(receipts[0]["fact_id"]), receipts[0])

    def test_wal_snapshot_includes_only_committed_records(self):
        with closing(self.store._connect()) as db:
            db.execute("SELECT count(*) FROM members").fetchone()
            first = self.store.create_member("已提交", "记录")["member_id"]
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE members SET display_name='未提交' WHERE member_id=?", (first,))
            self.assertTrue(Path(str(self.store.path) + "-wal").stat().st_size)
            new = self.migrate()
            self.assertEqual(new.get_member(first)["display_name"], "已提交")
            self.assertNotIn("未提交", self.file.read_text())
            db.rollback()

    def test_ephemeral_profile_and_unstructured_details_are_not_exported(self):
        db = self.store
        mid = db.create_member("private.name", "private.purpose", kind="temporary", cohort_id="private.cohort",
                               profile={"token": "private.profile"})["member_id"]
        db.activate_member(mid)
        task = db.assign_task(mid, "project", "goal", authority_ref="private.authority")
        fact = db.record_task_fact(task["assignment_id"], project_id="project", goal_ref="goal",
                                   unit_ref="unit", event_type="failure", source_system="host",
                                   source_ref="private.source", evidence=MemberFixture.evidence("private.ref"),
                                   details={"secret": "private.details"})
        new = self.migrate()
        self.assertNotIn("private.", self.file.read_text())
        self.assertEqual(new.get_member(mid)["status"], "reclaimed")
        self.assertEqual(new.get_fact(fact["fact_id"])["member_id"], mid)

    def test_never_replace_existing_or_nested_target(self):
        summary = backup(self.home, self.archive)
        self.target.mkdir()
        sentinel = self.target / "keep"
        sentinel.write_text("保留")
        link = self.root / "alias"
        link.symlink_to(self.target)
        for path in (self.home, self.archive, self.target, link, link / "dest",
                     self.home / "inner", self.archive / "inner"):
            with self.subTest(target=path), self.assertRaises(MemberError):
                restore(self.archive, path, summary["sha256"])
        for path in (self.home / "inner", self.archive, link):
            with self.assertRaises(MemberError):
                backup(self.home, path)
        self.assertEqual(sentinel.read_text(), "保留")

    def test_invalid_source_permissions_markers_sidecars_and_schema(self):
        self.home.chmod(0o755)
        with self.assertRaises(MemberError):
            backup(self.home, self.archive)
        self.home.chmod(0o700)
        seal = self.home / "roster-v1.json"
        seal.write_text('"local"')
        with self.assertRaises(MemberError):
            backup(self.home, self.archive)
        seal.write_text(_json(self.org))
        sidecar = Path(str(self.store.path) + "-wal")
        sidecar.symlink_to(seal)
        with self.assertRaises(MemberError):
            backup(self.home, self.archive)
        sidecar.unlink()
        with closing(self.store._connect()) as db:
            db.execute("CREATE TABLE unexpected(name TEXT)")
        with self.assertRaises(MemberError):
            backup(self.home, self.archive)
        self.assertFalse(self.archive.exists())

    def test_archive_validation_even_when_digest_matches(self):
        backup(self.home, self.archive)
        raw = self.file.read_bytes()
        self.file.chmod(0o600)
        for mutate in (
            lambda data: data.update(schema=900),
            lambda data: data["tables"].update(leases=[]),
            lambda data: data["charter"].update(policy="wrong"),
            lambda data: data["charter"]["founders"].update({"core.decision": WORKERS[0]}),
            lambda data: data["tables"]["members"][0].update(created_at=0.0),
            lambda data: data["tables"]["members"][0].update(profile_json='{"token":"test"}'),
            lambda data: data["tables"]["members"][0].update(display_name="api_key=fixture"),
            lambda data: data["tables"]["members"].pop(),
        ):
            data = json.loads(raw)
            mutate(data)
            payload = _json(data).encode()
            self.file.write_bytes(payload)
            with self.assertRaises((ValueError, sqlite3.Error)):
                restore(self.archive, self.target, sha256(payload).hexdigest())
            self.assertFalse(self.target.exists())
