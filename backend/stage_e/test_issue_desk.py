"""Disposable private spaces and synthetic receipt databases only."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, issue_desk as desk, personal_space
from .dialogue_store import Conflict


class IssueDesk(TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline only")))
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.service = self.open_space(self.home, True)
        self.wb = self.service.host.workbench
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.reader = desk._exporter()
        self.store = self.root / "receipts"
        self.store.mkdir(mode=0o700)
        self.db = self.store / self.reader.DB
        self.policy = self.root / "PRIVATE.json"

    def open_space(self, home, create=False):
        host = personal_space.open_space(home, create=create)
        service = host.dialogue = dialogue.Dialogue(host)
        self.addCleanup(service.close)
        return service

    def write(self, **extra):
        self.policy.write_text(json.dumps(dict(self.rules, **extra)))
        self.policy.chmod(0o600)

    def fixture(self, count=1, *, local=False, titles=False, ttl=300, tracked=True):
        specific = (dict(schema=self.reader.LOCAL, allowQueue=False) if local else
                    dict(schema="zhan.github-pull-policy/v1", accountId="a"*32, queueId="b"*32))
        self.rules = dict(repository="PRIVATE/Example", store=str(self.store),
                          expiresAt=int(time.time())+ttl, ttlSeconds=3600,
                          allowPull=False, includeTitles=titles, **specific)
        self.write()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE owner (scope TEXT NOT NULL)")
            db.execute("INSERT INTO owner VALUES (?)", (self.reader.scope_for(self.rules),))
            db.execute("CREATE TABLE receipts (id TEXT PRIMARY KEY,digest,reference,received,title)")
            db.execute("CREATE TABLE local_jobs (body TEXT)")
            db.execute("INSERT INTO local_jobs VALUES ('PRIVATE-payload')")
            if tracked:
                db.execute("CREATE TABLE queue_confirmations (id TEXT PRIMARY KEY,deliveries,"
                           "confirmed,last_confirmed)")
            for i in range(1, count+1):
                key = sha256(str(i).encode()).hexdigest()
                db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",
                           (key, "PRIVATE-digest", f"#{i}", 111, "本机标题🌼"))
                if tracked:
                    db.execute("INSERT INTO queue_confirmations VALUES (?,2,1,123)", (key,))
        self.db.chmod(0o600)

    def mount(self):
        config = desk.configure(self.policy)
        self.addCleanup(config.close)
        self.wb.issue_config = config
        self.assertNotIn(str(self.root), repr(config))
        return config

    def read(self, page=1, **extra):
        result = desk.handle(self.service, dict(op="issues", page=page, **extra))
        self.assertEqual(set(result), {"version", "liveDispatch", "actionAllowed", "connected",
                                       "page", "more", "revision", "validUntil", "document"})
        self.assertEqual(result["version"], 1)
        self.assertIs(result["actionAllowed"], False)
        self.assertIs(result["liveDispatch"], False)
        self.assertEqual(result["page"], page)
        for text in ("PRIVATE", str(self.root), "a"*32, "b"*32):
            self.assertNotIn(text, str(result))
        return result

    def test_default_and_closed_request_shape(self):
        self.assertEqual(self.read(), dict(version=1, liveDispatch=False, actionAllowed=False,
                         page=1, connected=False, more=False, revision=None, validUntil=None, document=None))
        body = dict(op="issues", page=1)
        for bad in (None, {}, {"op":"issues"}, dict(body, op="pull"), dict(body, path="PRIVATE"),
                    dict(body, page=2), dict(body, page=True), dict(body, page=0), dict(body, page=1.0),
                    dict(body, page=1000001, revision="a"*64), dict(body, revision=None),
                    dict(body, revision="a"*63), dict(body, revision="A"*64)):
            with self.subTest(bad=bad), self.assertRaises(Conflict):
                desk.handle(self.service, bad)

    def test_empty_offline_store_and_view_deadline(self):
        self.fixture(0, ttl=3600, local=True, tracked=False)
        self.mount()
        before = int(time.time()*1000)
        result = self.read()
        self.assertTrue(result["connected"])
        self.assertIs(result["more"], False)
        self.assertIsNone(result["document"])
        self.assertRegex(result["revision"], "^[0-9a-f]{64}$")
        self.assertLessEqual(before+900000, result["validUntil"])
        self.assertLessEqual(result["validUntil"], int(time.time()*1000)+900000)

    def test_local_matches_cli_without_creating_files_or_changing_store(self):
        self.fixture(2, local=True, titles=True)
        output = self.root / "cli.json"
        self.reader.export(self.policy, output)
        def snapshot():
            return {p:(p.read_bytes(), p.stat().st_ctime_ns) for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        with patch.dict(sys.modules, {"zhan_intake_export":None, "pull_issue_intake":None,
                                      "local_issue_intake":None}):
            self.mount()
            result = self.read()
        self.assertEqual(before, snapshot())
        self.assertEqual(result["validUntil"], self.rules["expiresAt"]*1000)
        doc = result["document"]
        self.assertEqual(doc, json.loads(output.read_bytes()))
        self.assertEqual(doc["schema"], "zhan.github-local-received/v1")
        self.assertEqual(doc["items"][0]["title"], "本机标题🌼")
        self.assertEqual(doc["items"][0]["queue"], dict(deliveries=2, confirmed=1, lastConfirmedAt=123))

    def test_installed_layout_only_loads_its_absolute_tool(self):
        self.fixture(local=True)
        kit = self.root / "模拟安装"
        tools = kit / "tools"
        tools.mkdir(parents=True)
        (kit / "start.py").touch()
        exporter = tools / "zhan_intake_export.py"
        exporter.write_bytes(Path(self.reader.__file__).read_bytes())
        with patch.object(desk, "__file__", str(kit / "backend/stage_e/issue_desk.py")):
            config = self.mount()
            self.assertEqual(Path(config.reader.__file__), exporter)
            self.assertTrue(self.read()["connected"])
            exporter.rename(tools / "other.py")
            with self.assertRaises(ValueError):
                desk.configure(self.policy)

    def test_cloud_older_records_unknown_and_titles_filtered(self):
        self.fixture(tracked=False)
        self.mount()
        doc = self.read()["document"]
        self.assertEqual(doc["schema"], "zhan.github-received/v2")
        self.assertEqual(doc["items"][0]["title"], "")
        self.assertIsNone(doc["items"][0]["queue"])
        output = self.root / "cli.json"
        self.reader.export(self.policy, output, confirmations=True)
        self.assertEqual(doc, json.loads(output.read_bytes()))

    def test_pages_and_confirmation_only_update(self):
        self.fixture(200)
        self.mount()
        first = self.read()
        revision = first["revision"]
        second = self.read(2, revision=revision)
        self.assertIs(first["more"], True)
        self.assertIs(second["more"], False)
        self.assertEqual(second["revision"], revision)
        refs = [r["reference"] for result in (first, second) for r in result["document"]["items"]]
        self.assertEqual(refs, [f"#{i}" for i in range(200, 0, -1)])
        self.assertIsNone(self.read(1000000, revision=revision)["document"])
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE queue_confirmations SET confirmed=2")
        for page in (1, 2):
            with self.assertRaises(Conflict):
                self.read(page, revision=revision)
        latest = self.read()
        self.assertNotEqual(latest["revision"], revision)
        self.assertEqual(latest["document"]["items"][0]["queue"]["confirmed"], 2)

    def test_invalid_configuration_is_private_and_releases_fds(self):
        self.fixture()
        link = self.root / "link"
        link.symlink_to(self.policy)
        def invalid(path):
            with self.assertRaises(ValueError) as error:
                desk.configure(path)
            self.assertNotIn("PRIVATE", str(error.exception))
            self.assertNotIn(str(self.root), str(error.exception))
        before = set(os.listdir("/proc/self/fd"))
        for path in (None, "PRIVATE.json", self.root / "missing", link):
            invalid(path)
        for change in ({"repository":"Other/Owner"}, {"expiresAt":1}, {"extra":None}):
            self.write(**change)
            invalid(self.policy)
        self.write()
        self.db.chmod(0o644)
        invalid(self.policy)
        self.db.chmod(0o600)
        self.policy.chmod(0o640)
        invalid(self.policy)
        self.assertEqual(before, set(os.listdir("/proc/self/fd")))

    def test_replacement_of_identical_policy_or_database(self):
        self.fixture()
        for path in (self.db, self.policy):
            with self.subTest(path=path.name):
                service = self.open_space(self.home)
                config = service.host.workbench.issue_config = desk.configure(self.policy)
                self.addCleanup(config.close)
                body = dict(op="issues", page=1)
                desk.handle(service, body)
                other = self.root / "new"
                other.write_bytes(path.read_bytes())
                other.chmod(0o600)
                other.replace(path)
                with self.assertRaises(Conflict):
                    desk.handle(service, body)

    def test_lock_failure_expiration_and_close_never_replay(self):
        self.fixture()
        config = self.mount()
        self.read()
        with self.reader.lock_store(self.rules), self.assertRaises(Conflict):
            self.read()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("BEGIN EXCLUSIVE")
            with self.assertRaises(Conflict):
                self.read()
        with patch("time.time", return_value=self.rules["expiresAt"]), self.assertRaises(Conflict):
            self.read()
        with patch.object(config.reader, "project_page", side_effect=RuntimeError("PRIVATE")):
            with self.assertRaises(Conflict) as error:
                self.read()
            self.assertNotIn("PRIVATE", str(error.exception))
        config.close()
        config.close()
        with self.assertRaises(Conflict):
            self.read()

    def test_no_wal_sidecars_or_payload_view(self):
        self.fixture()
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        with self.assertRaises(ValueError):
            desk.configure(self.policy)
        self.assertEqual(list(self.store.iterdir()), [self.db])
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("ALTER TABLE receipts RENAME TO original")
            db.execute("CREATE VIEW receipts AS SELECT id,reference,received,body AS title "
                       "FROM original CROSS JOIN local_jobs")
        with self.assertRaises(ValueError):
            desk.configure(self.policy)

    def test_policy_revoked_during_projection(self):
        self.fixture(titles=True)
        config = self.mount()
        project = config.reader.project_page
        def revoke(*args, **kwargs):
            result = project(*args, **kwargs)
            self.write(includeTitles=False)
            return result
        with patch.object(config.reader, "project_page", side_effect=revoke), self.assertRaises(Conflict):
            self.read()
        self.write()
        with self.assertRaises(Conflict):
            self.read()

    def test_missing_local_confirmation_or_bad_counts_are_not_unknown_cloud_history(self):
        self.fixture(local=True)
        self.mount()
        self.read()
        for sql in ("UPDATE queue_confirmations SET confirmed=3", "DELETE FROM queue_confirmations"):
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute(sql)
            with self.assertRaises(Conflict):
                self.read()

    def test_remount_same_space_still_requires_fresh_first_page(self):
        self.fixture()
        config = self.mount()
        old = self.read()["revision"]
        self.service.close()
        self.service = self.open_space(self.home)
        self.service.host.workbench.issue_config = config
        with self.assertRaises(Conflict):
            self.read(2, revision=old)
        self.assertNotEqual(self.read()["revision"], old)

    def test_owner_at_both_ends_and_space_boundary(self):
        self.fixture()
        config = self.mount()
        self.read()
        other = self.open_space(Path(self.enterContext(TemporaryDirectory())), True)
        other.host.workbench.issue_config = config
        with self.assertRaises(Refusal):
            desk.handle(other, dict(op="issues", page=1))
        with patch.object(self.service.host, "personal_space", False), self.assertRaises(Refusal):
            self.read()
        with patch.object(self.wb, "issue_config", None), self.assertRaises(Refusal):
            self.read()
        with patch.object(self.wb, "session", "other"), self.assertRaises(Refusal):
            self.read()
        with patch.object(self.service.host.deliberations, "authorize", side_effect=[True, False]), \
                self.assertRaises(Refusal):
            self.read()
        self.service.close()
        with self.assertRaises(Refusal):
            self.read()
