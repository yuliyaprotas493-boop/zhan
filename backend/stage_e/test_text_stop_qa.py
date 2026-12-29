"""Withdrawal and interrupted hand-off checks in a temporary installed text project."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from time import monotonic, sleep
from unittest import mock

from . import development_intake, test_text_commission_qa as qa, text_programs, text_service, work_site
from .project_shelf import Shelf

MATERIALS = {"notes/天气.md": "清晨的云朵。\r\n".encode(), "untouched.rst": b"appendix\n"}


class TextStop(qa.Commission):
    # Share enrollment and temporary project setup, without rerunning the original suite.
    test_unedited_page_break = test_resume_until_receipts = None

    def open(self):
        super().open()
        self.service.workspace.authorize = self.f.manager.check

    def assert_no_approval(self):
        self.assertFalse(list((self.inbox/"trial-requests").glob("*.decision")))
        self.assertFalse(list((self.inbox/"review-requests").glob("*.sig")))
        for name in ("decision-1.json", "approved-plan.json", "meta.json", "acceptance.json"):
            self.assertFalse((self.folder/name).exists(), name)
        self.assertEqual(work_site.materials(self.f.data/"samples", sealed=True), MATERIALS)

    def wait_for_file(self, path, task):
        # Synchronize on publication, never on an estimate of process startup time.
        deadline = monotonic() + 120
        while not path.is_file():
            if task.done():
                task.result()
                self.assertTrue(path.is_file(), "worker ended before the checkpoint")
            self.assertLess(monotonic(), deadline, "checkpoint timed out")
            sleep(.02)

    def test_pause_then_missing_reference(self):
        self.project(MATERIALS)
        self.request()
        gid, f = self.gid, self.f
        role, ref, action = text_service.pending(self.folder, self.inbox)
        self.assertEqual((role, action), ("engineer", "edit"))
        checkout = text_programs.location(self.profile)/role/(ref+".order")
        candidate = self.inbox/"engineering-requests"/(ref+".candidate")
        self.assertFalse(checkout.exists())
        # The ordinary shared goal lock permits checkout but prevents publication
        # until the owner has actually paused this already running operation.
        with ThreadPoolExecutor(max_workers=2) as pool:
            with work_site.command(f.data, gid):
                worker = pool.submit(self.service.tick)
                self.wait_for_file(checkout, worker)
                self.assertFalse(worker.done())
                pause = pool.submit(f.host.control, gid, "pause")
                self.wait_for_file(self.folder/"development-paused", pause)
                self.assertFalse(worker.done())
            self.assertTrue(pause.result()["paused"])
            worker.result()
        # A lock timeout would have yielded "wait" with zero failures.
        self.assertEqual(self.service.failures[gid][1], 1)
        self.assertFalse(candidate.exists())
        self.assert_no_approval()
        self.service.tick()
        self.assertIsNone(text_service.pending(self.folder, self.inbox))
        self.assertFalse(f.host.control(gid, "resume")["paused"])
        self.service.tick()
        self.assertTrue(candidate.is_file())
        self.assertEqual(self.remaining(), 0)
        f.queue._step(gid)
        self.assertEqual(text_service.pending(self.folder, self.inbox)[::2], ("reviewer", "inspect"))
        trial = (self.folder/"trial-1.json").read_bytes()
        # Removing an untouched reference file must not be masked by a complete
        # engineering tree. This is still the same single in-flight order.
        reference = f.data.parent/"reference/samples/untouched.rst"
        displaced = reference.rename(f.data.parent/"reference/withheld")
        self.service.tick()
        self.assertEqual(self.service.failures[gid][1], 1)
        self.assert_no_approval()
        with self.assertRaises(ValueError):
            self.shelf.inspect(self.plan["id"])
        displaced.rename(reference)
        self.assertEqual((self.folder/"trial-1.json").read_bytes(), trial)
        self.assertEqual(self.service.originals(), MATERIALS)
        self.assertEqual(self.remaining(), 0)

    def test_revoked_after_commit(self):
        self.project(MATERIALS)
        f = self.f
        # Stop between the durable quota transaction and mandate publication.
        with mock.patch.object(development_intake, "_project", side_effect=OSError("interrupted")):
            self.assertEqual(f.send()[0], 503)
        with closing(development_intake._db(f.manager, read_only=True)) as db:
            (gid, mandate), = db.execute("SELECT goal,mandate FROM development_orders")
        self.assertEqual(self.remaining(), 0)
        self.assertFalse(f.host.workbench.gdir(gid).exists())
        revoke = f.work/"DEVELOPMENT_REVOKED"
        revoke.touch()
        with self.assertRaises(ValueError):
            self.shelf.inspect(self.plan["id"])
        self.assertEqual(f.send()[0], 403)
        self.assertFalse(f.host.workbench.gdir(gid).exists())
        revoke.unlink()
        self.restart()
        self.assertEqual(f.send()[1]["id"], gid)
        self.assertEqual(f.send(requestId="second-window")[1]["id"], gid)
        self.assertEqual(list(f.host.workbench.root.glob("g-*")), [f.host.workbench.gdir(gid)])
        self.assertEqual(json.loads((f.host.workbench.gdir(gid)/"mandate.json").read_bytes()), mandate)
        self.assertEqual(self.remaining(), 0)

    def test_truncated_candidate_is_not_replaced(self):
        self.project(MATERIALS)
        self.request()
        f = self.f
        order, = (self.inbox/"engineering-requests").glob("*.json")
        candidate = order.with_suffix(".candidate")
        incomplete = b'{"round":1,'
        candidate.write_bytes(incomplete)
        f.queue._process(self.gid, review_only=False)
        self.assertTrue((self.folder/"development-stop.json").is_file())
        self.restart()
        f.queue._step(self.gid)
        with mock.patch.object(self.service.engine, "invoke") as launch:
            self.service.tick()
            launch.assert_not_called()
        self.assertEqual(candidate.read_bytes(), incomplete)
        self.assertFalse((self.folder/"trial-1.json").exists())
        self.assertEqual(f.host.view(self.gid)["development"]["phase"], "blocked")
        self.assert_no_approval()
        self.assertEqual(self.remaining(), 0)

    def test_reviewer_stop_blocks_both_roles(self):
        self.project(MATERIALS)
        self.request()
        marker = text_programs.location(self.profile)/"reviewer/STOP"
        marker.touch(exist_ok=False)
        self.addCleanup(marker.unlink)  # Only for isolation of the shared temporary pair.
        with mock.patch.object(self.service.engine, "invoke") as launch:
            for instant in (0, 3, 8, 30):
                with mock.patch.object(text_service, "monotonic", return_value=instant):
                    self.service.tick()
            launch.assert_not_called()
        self.assertIn(self.gid, self.service.holds)
        self.assertEqual(self.service.failures[self.gid][1], 3)
        self.assertFalse(list((self.inbox/"engineering-requests").glob("*.candidate")))
        self.assert_no_approval()
        self.assertEqual(self.f.host.view(self.gid)["statusLabel"], "需核对运行条件")
        self.service.stop.set()
        self.service.engine.close()
        self.f.close()
        fresh = Shelf(self.profile, "c"*32, lambda: True)
        with self.assertRaises(ValueError):
            fresh.inspect(self.plan["id"])
        with self.assertRaisesRegex(ValueError, "停用"):
            text_programs.enroll(self.seal, self.profile, self.desktop.owner, lambda: True)
        self.assertTrue(marker.is_file())
        for role, person in self.people.items():
            public = text_programs.location(self.profile)/role/"public.json"
            self.assertEqual(json.loads(public.read_bytes()), person)
