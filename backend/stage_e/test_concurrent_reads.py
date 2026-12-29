"""The live member registry may also be read by the owner's V9 window."""
from contextlib import closing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from verification import project_review
from . import test_work_order as fixture, work_site


class AtomicFile(TestCase):
    def test_linux_volume_without_anonymous_temporary_files(self):
        from .local_project import _new_file
        with TemporaryDirectory() as tmp, mock.patch.object(os, "O_TMPFILE", 0, create=True):
            root = Path(tmp)
            for name in ("goal/mandate.json", "review-requests/signed.sig", "local/policy.json"):
                path = root/name
                path.parent.mkdir()
                _new_file(path,b"first")
                with self.assertRaises(FileExistsError):
                    _new_file(path,b"other")
                self.assertEqual(path.read_bytes(),b"first")
                self.assertEqual(path.stat().st_nlink,1)
                self.assertEqual(list(path.parent.iterdir()),[path])
            self.assertEqual(len(list(root.iterdir())),3)


class ConcurrentReads(TestCase):
    def setUp(self):
        self.f = f = fixture.Issued()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def overlap(self, *, stop=False, write=False, always=False):
        f = self.f
        changes = []
        holder = work_site._holder
        registry = f.manager.registry

        def read(*args, **kwargs):
            result = holder(*args, **kwargs)
            if not changes or always:
                directory = registry.path.parent
                before = directory.stat().st_ctime_ns
                db_time = registry.path.stat().st_ctime_ns
                with closing(registry._connect()) as parallel:
                    self.assertEqual(parallel.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                    parallel.execute("SELECT count(*) FROM assignments").fetchone()
                    if write:
                        parallel.execute("PRAGMA user_version=101")
                if stop:
                    (f.work/"DEVELOPMENT_REVOKED").touch()
                changes.append((before != directory.stat().st_ctime_ns,
                                db_time != registry.path.stat().st_ctime_ns))
            return result
        return changes, mock.patch.object(work_site, "_holder", side_effect=read)

    def test_concurrent_read_rechecks_all_terms_without_writing(self):
        f = self.f
        f.issue()
        site = work_site.Site(f.data, f.goal)
        original = site.registry.read_bytes()
        changes, overlap = self.overlap()
        with overlap as observed:
            self.assertIs(site.current(), site)
        self.assertEqual(changes, [(True, False)])
        self.assertEqual(observed.call_count, 2*len(work_site.FUNCTIONS))
        self.assertEqual(site.registry.read_bytes(), original)
        self.assertFalse(f.path.exists())

    def test_owner_read_still_open_at_the_end_of_the_first_snapshot(self):
        f = self.f
        f.issue()
        site = work_site.Site(f.data, f.goal)
        holder = work_site._holder
        connections = []

        def open_view(*args, **kwargs):
            result = holder(*args, **kwargs)
            if not connections:
                db = self.enterContext(closing(f.manager.registry._connect()))
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertGreater(db.execute("SELECT count(*) FROM assignments").fetchone()[0], 0)
                connections.append(db)
            return result

        with mock.patch.object(work_site, "_holder", side_effect=open_view) as observed:
            self.assertIs(site.current(),site)
        self.assertEqual(observed.call_count,2*len(work_site.FUNCTIONS))
        self.assertFalse(f.path.exists())

    def test_registry_opens_between_wal_and_shm_checks(self):
        f = self.f
        f.issue()
        registry = f.manager.registry
        exists, connections = os.path.lexists, []
        before = registry.path.read_bytes()

        def interleave(path):
            result = exists(path)
            if str(path)==str(registry.path)+"-wal" and not result and not connections:
                db = self.enterContext(closing(registry._connect()))
                connections.append(db)
                db.execute("SELECT count(*) FROM assignments").fetchone()
            return result

        with mock.patch.object(os.path,"lexists",side_effect=interleave):
            site = work_site.Site(f.data,f.goal)
        self.assertTrue(connections)
        self.assertEqual(site.mandate["goal"],f.goal)
        self.assertEqual(registry.path.read_bytes(),before)
        self.assertFalse(f.path.exists())

    def test_idle_registry_connection_holds_no_snapshot_or_checkpoint(self):
        f = self.f
        registry = f.manager.registry
        files = [Path(str(registry.path)+suffix) for suffix in ("-wal","-shm")]
        self.assertFalse(any(p.exists() for p in files))
        with f.queue.serve(lambda _:None):
            inode = [p.stat().st_ino for p in files]
            for n in range(4):
                with closing(registry._connect()) as db:
                    db.execute(f"PRAGMA user_version={n+1}")
                    self.assertEqual(tuple(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()),(0,0,0))
                with work_site._reader(registry.path) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],n+1)
                self.assertEqual([p.stat().st_ino for p in files],inode)
        self.assertFalse(any(p.exists() for p in files))

    def test_recheck_observes_revocation_and_never_resubmits(self):
        f = self.f
        f.issue()
        changes, overlap = self.overlap(stop=True)
        with overlap, self.assertRaisesRegex(ValueError, "撤权"):
            f.hand_back()
        self.assertEqual(changes, [(True, False)])
        self.assertFalse(f.path.exists())

    def test_concurrent_commit_stays_a_hard_stop(self):
        f = self.f
        f.issue()
        site = work_site.Site(f.data, f.goal)
        changes, overlap = self.overlap(write=True)
        with overlap as observed, self.assertRaises(ValueError):
            site.current()
        self.assertEqual(changes, [(True, True)])
        self.assertEqual(observed.call_count, len(work_site.FUNCTIONS))
        self.assertFalse(f.path.exists())

    def test_repeated_uncertainty_is_bounded(self):
        f = self.f
        f.issue()
        site = work_site.Site(f.data, f.goal)
        _, overlap = self.overlap(always=True)
        with overlap as observed, self.assertRaises(ValueError):
            site.current()
        self.assertEqual(observed.call_count, 3*len(work_site.FUNCTIONS))
        self.assertFalse(f.path.exists())

    def test_lost_publication_uses_only_the_original_signed_receipt(self):
        f = self.f
        ref = f.pending()
        project_review.decide(*f.audit,ref,f.tested,"pass","测试夹具输出与要求一致",
                              ["确认 list.tsx 的返回值"],[f.log])
        f.queue._step(f.goal)
        self.assertEqual(f.host.advance(f.goal)["status"],"awaiting_review")
        inbox = f.work/"private/review-requests"
        original = project_review.publish_once

        def stop_after_signing(path, blob):
            if path.suffix == ".sig" and path.parent == inbox:
                raise OSError("lost publication")
            original(path, blob)

        with mock.patch.object(project_review,"publish_once",side_effect=stop_after_signing):
            with self.assertRaisesRegex(OSError,"lost publication"):
                project_review.settle(*f.audit,ref,f.tested)
        self.assertFalse(list(inbox.glob("*.sig")))
        request, = inbox.glob("*.json")
        signature = f.reviewer.home/ref/(request.stem+".sig")
        raw = signature.read_bytes()
        self.assertEqual(len(raw),64)
        with mock.patch.object(f.reviewer,"authorize",side_effect=AssertionError("duplicate signature")):
            signature.write_bytes(b"\0"*64)
            with self.assertRaises(ValueError):
                project_review.settle(*f.audit,ref,f.tested)
            self.assertFalse(list(inbox.glob("*.sig")))
            signature.write_bytes(raw)
            (f.reviewer.home/"STOP").touch()
            with self.assertRaises(ValueError):
                project_review.settle(*f.audit,ref,f.tested)
            (f.reviewer.home/"STOP").unlink()
            self.assertEqual(project_review.settle(*f.audit,ref,f.tested),(True,1))
        self.assertEqual((inbox/signature.name).read_bytes(),raw)
        self.assertFalse(os.path.lexists(f.folder/"acceptance.json"))

    def test_signed_trial_waits_for_the_reader_before_submitting_once(self):
        f = self.f
        ref = f.pending()
        project_review.decide(*f.audit,ref,f.tested,"pass","测试夹具输出与要求一致",
                              ["确认 list.tsx 的返回值"],[f.log])
        workbench = f.host.workbench
        with mock.patch.object(workbench,"submit",wraps=workbench.submit) as admitted:
            with work_site.command(f.data,f.goal,exclusive=True):
                f.queue.scan()
                self.assertFalse((f.folder/"development-stop.json").exists())
                self.assertFalse((f.folder/"meta.json").exists())
                self.assertIn(f.goal, f.queue.waiting)
                self.assertEqual(admitted.call_count,0)
            f.queue.scan()
            f.queue.scan()
            self.assertEqual(admitted.call_count,1)
            self.assertTrue((f.folder/"approved-plan.json").is_file())
            self.assertTrue((f.folder/"meta.json").is_file())
            self.assertNotIn(f.goal,f.queue.waiting)
