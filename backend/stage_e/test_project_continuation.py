"""Local permission lifecycle and read-only status projection. No actors or approvals here."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import digest
from . import personal_space, project_continuation as pc


class JournalChecks(TestCase):
    def setUp(self):
        temp=TemporaryDirectory(prefix="zhan-continued-owner-")
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        self.profile=base/"owner"
        self.profile.mkdir(mode=0o700)
        personal_space.open_space(self.profile,create=True)
        self.owner=digest(personal_space._sealed(self.profile))
        self.store=pc.Journal(self.profile,self.owner)
        self.app=digest("not-a-package")
        self.batch=pc.Batch(base/"team",dict(id=digest("slot"),title="My 文档"),
                           {"g-abcdef1234":digest("one"),"g-9876543210":digest("two")},digest("binding"))
        self.batch.root.mkdir(parents=True)
        self.first,self.second=[self.batch.root/gid for gid in self.batch.orders]
        self.first.mkdir()
        self.second.mkdir()

    def test_reading_does_not_create_or_start(self):
        self.assertEqual(self.store.entries(),[])
        self.assertFalse(self.store.exists())
        a=pc.preview(self.batch,"a")
        b=pc.preview(self.batch,"b")
        self.assertEqual((a["orders"],a["unfinished"]),(2,2))
        self.assertNotEqual(a["preview"],b["preview"])
        (self.first/"development-paused").touch()
        self.assertEqual(pc.preview(self.batch,"a")["unfinished"],1)
        pending=[]
        self.assertEqual(self.batch.progress(pending=pending),(0,1))
        self.assertEqual(pending,[self.second.name])
        (self.second/"development-stop.json").write_text('{}')
        self.assertIsNone(pc.preview(self.batch,"a"))
        with self.assertRaises(ValueError):
            self.store.issue(self.batch,self.app)
        self.assertFalse(self.store.exists())

    def test_scope_is_single_and_withdrawal_fences_old_work(self):
        row=self.store.issue(self.batch,self.app)
        self.assertEqual(row.view(None)["phase"],"queued")
        self.assertEqual(row.view(row.revision)["phase"],"working")
        self.assertTrue(pc.Journal(self.profile,self.owner).live(row))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.issue(self.batch,self.app)
        with self.assertRaises(ValueError):
            self.store.stop(row.id,"e"*64)
        self.assertTrue(self.store.live(row))
        self.store.stop(row.id,row.revision)
        self.store.stop(row.id,row.revision)
        self.assertFalse(self.store.live(row))
        newer=self.store.issue(self.batch,self.app)
        self.assertFalse(self.store.update(row,"returned",2))
        self.assertNotEqual(row.revision,newer.revision)
        with self.assertRaises(ValueError):
            self.store.stop(row.id,row.revision)
        self.assertTrue(self.store.live(newer))
        self.assertEqual(self.store.entries(),[newer])

    def test_final_check_can_cancel_the_first_grant_without_poisoning_the_journal(self):
        def refuse():
            self.assertEqual(self.store.entries(), [])
            raise ValueError("changed before receipt")
        with self.assertRaisesRegex(ValueError,"changed before receipt"):
            self.store.issue(self.batch,self.app,confirm=refuse)
        self.assertIsNone(self.store.current(self.batch.plan["id"]))
        self.assertEqual(self.store.entries(), [])
        self.assertTrue(self.store.live(self.store.issue(self.batch,self.app)))

    def test_interrupted_first_issue_never_leaves_an_unreadable_index(self):
        err = sqlite3.OperationalError("interrupted")
        for target in (pc.sqlite3, pc):
            name = "connect" if target is pc.sqlite3 else "_new_file"
            with patch.object(target,name,side_effect=err), self.assertRaises(sqlite3.OperationalError):
                self.store.issue(self.batch,self.app)
            self.assertFalse(self.store.exists())
        connect = sqlite3.connect
        def interrupt(path,*args,**kwargs):
            if path == ":memory:":
                return connect(path,*args,**kwargs)
            self.assertGreater(self.store.file.stat().st_size,0)
            raise err
        with patch.object(pc.sqlite3,"connect",interrupt), self.assertRaises(sqlite3.OperationalError):
            self.store.issue(self.batch,self.app)
        self.assertEqual(self.store.entries(),[])
        self.assertIsNone(self.store.current(self.batch.plan["id"]))
        self.assertIsNone(self.store.current(digest("other")))
        self.assertTrue(self.store.live(self.store.issue(self.batch,self.app)))

    def test_unrecognized_journal_is_never_replaced_or_initialized(self):
        file = self.store.file
        sidecar = file.with_name(file.name+"-journal")
        sidecar.write_bytes(b"unmatched")
        with self.assertRaises(ValueError):
            self.store.issue(self.batch,self.app)
        self.assertFalse(self.store.exists())
        self.assertEqual(sidecar.read_bytes(),b"unmatched")
        sidecar.unlink()
        with sqlite3.connect(file) as db:
            db.execute("CREATE TABLE unrecognized(id)")
        before=file.read_bytes()
        with self.assertRaises(sqlite3.OperationalError):
            self.store.issue(self.batch,self.app)
        self.assertEqual(file.read_bytes(),before)

    def test_changed_permission_cannot_be_stopped_or_replaced_from_a_stale_preview(self):
        first = self.store.issue(self.batch,self.app,replacing=pc.grant_stamp(None))
        live = pc.grant_stamp(first)
        expected = pc.grant_stamp(first,withdrawn=True)
        self.assertNotEqual(live,expected)
        self.store.stop(first.id,first.revision,expected=live)
        self.assertEqual(pc.grant_stamp(self.store.current(first.id)),expected)
        with self.assertRaises(ValueError):
            self.store.stop(first.id,first.revision,expected=live)
        newer = self.store.issue(self.batch,self.app,replacing=expected)
        self.store.stop(newer.id,newer.revision)
        for stale in (live,expected,pc.grant_stamp(None)):
            with self.assertRaises(ValueError):
                self.store.issue(self.batch,self.app,replacing=stale)
        self.assertEqual(self.store.current(first.id).revision,newer.revision)
        self.assertEqual(self.store.current(first.id).phase,"stopped")

    def test_concurrent_stop_cannot_be_overwritten(self):
        row=self.store.issue(self.batch,self.app)
        with ThreadPoolExecutor(max_workers=2) as group:
            update=group.submit(self.store.update,row,"granted",1)
            self.store.stop(row.id,row.revision)
            update.result()
        self.assertFalse(self.store.update(row,"returned",2))
        self.assertEqual(self.store.entries()[0].phase,"stopped")
        newer=self.store.issue(self.batch,self.app)
        self.assertTrue(self.store.update(newer,"attention",0))
        self.assertFalse(self.store.live(newer))
        self.store.stop(newer.id,newer.revision)
        self.assertEqual(self.store.entries()[0].phase,"stopped")

    def test_revocation_and_mismatched_identity_deny(self):
        row=self.store.issue(self.batch,self.app)
        with self.assertRaises(ValueError):
            pc.Journal(self.profile,digest("different owner")).entries()
        self.store.stop(row.id,row.revision)
        for name in ("REVOKED","DELIBERATIONS_REVOKED"):
            stop=self.profile/"desk"/name
            stop.touch()
            with self.assertRaises(ValueError):
                self.store.issue(self.batch,self.app)
            stop.unlink()
        self.assertEqual(self.store.entries()[0].phase,"stopped")
        elsewhere=self.profile/"wrong"
        self.store.file.rename(elsewhere)
        self.store.file.symlink_to(elsewhere)
        with self.assertRaises(ValueError):
            self.store.entries()

    def test_report_alone_is_never_a_return(self):
        meta=dict(paused=False,status="completed",capsule=dict(integrity="a"*64))
        report=dict(verdict="PASS",task_passed=True,integrity_passed=True,verifiedCapsule="a"*64)
        path=self.first/"verification-report.json"
        path.write_text(json.dumps(report))
        self.assertEqual(self.batch.progress(),(0,1))
        (self.first/"meta.json").write_text(json.dumps(meta))
        report.update(automaticDeliveryCheck=True,verifiedCapsule="b"*64)
        path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            self.batch.progress()
        report.update(verifiedCapsule="a"*64)
        path.write_text(json.dumps(report))
        self.assertEqual(self.batch.progress(),(1,1))
        (self.second/"development-paused").touch()
        self.assertIsNone(pc.preview(self.batch,"session"))
        self.assertFalse(self.store.exists())

    def test_terminal_observation_cannot_change_the_authorization(self):
        row=self.store.issue(self.batch,self.app)
        self.store.stop(row.id,row.revision)
        key=digest("final")
        (self.first/"meta.json").write_text(json.dumps(dict(status="completed",capsule=dict(integrity=key))))
        (self.first/"verification-report.json").write_text(json.dumps(dict(
            verdict="PASS",integrity_passed=True,task_passed=True,automaticDeliveryCheck=True,verifiedCapsule=key)))
        self.assertTrue(self.store.observe(row,self.batch))
        self.assertFalse(self.store.observe(row,self.batch))
        item=self.store.current(row.id)
        self.assertEqual((item.phase,item.returned),("stopped",1))
        self.assertFalse(self.store.live(row))
        newer=self.store.issue(self.batch,self.app)
        self.assertFalse(self.store.observe(row,self.batch))
        self.assertEqual(self.store.current(row.id),newer)
