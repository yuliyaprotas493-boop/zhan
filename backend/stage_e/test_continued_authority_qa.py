"""ZM-07 independent checks. All orders and progress records are local test data."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace as NS
from unittest import TestCase, mock

from batch2_protocol import digest
from . import continued_projects as cp, continued_worker as cw, personal_space
from . import project_continuation as pc, test_text_commission_qa as qa


def desk(desktop, seal):
    current = NS(desktop=desktop, host=NS(workbench=NS(trial=seal)),
                 personal=True, session="a"*32, authorize=lambda: True, info={})
    return cp.Supervisor(current, None)


def stop_body(s, row):
    return dict(id=row.id, revision=row.revision, session=s.current.session)


class Draining(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        profile = root/"personal"
        profile.mkdir(mode=0o700)
        personal_space.open_space(profile, create=True)
        self.desktop = NS(profile=profile, owner=digest(personal_space._sealed(profile)))
        self.seal = NS(digest=digest("test kit"))
        self.s = desk(self.desktop, self.seal)
        self.batch = pc.Batch(root/"project", dict(title="合成进度", id=digest("slot")),
                              {"g-1234567890": digest("order")}, digest("binding"))
        self.folder = self.batch.root/next(iter(self.batch.orders))
        self.folder.mkdir(parents=True)
        self.addCleanup(self.s.close)

    def grant(self):
        return self.s.journal.issue(self.batch, self.seal.digest)

    def test_stop_drains_and_counts_final_write(self):
        # Replace only installed launch and package check. The status result, journal,
        # stop, condition and loop are the real ones. No owner action is emitted.
        s, row = self.s, self.grant()
        started, draining, finish = Event(), Event(), Event()
        def launch(item):
            with cp.text_programs._pair() as (parent, child):
                child.settimeout(8)
                s.channel = parent
                started.set()
                if child.recv(1) != b"":
                    raise AssertionError("expected shutdown")
                draining.set()
                if not finish.wait(8):
                    raise AssertionError("drain barrier")
                key = digest("final")
                (self.folder/"meta.json").write_text(json.dumps(dict(
                    status="completed", capsule=dict(integrity=key))))
                (self.folder/"verification-report.json").write_text(json.dumps(dict(
                    verdict="PASS", integrity_passed=True, task_passed=True,
                    verifiedCapsule=key, automaticDeliveryCheck=True)))
                s.journal.observe(item, self.batch)
                return "retired"
        with mock.patch.object(cp.text_programs, "_seal"), mock.patch.object(s, "_launch", launch), \
                ThreadPoolExecutor(max_workers=1) as pool:
            s.start()
            self.assertTrue(started.wait(8))
            task = pool.submit(s.stop, stop_body(s, row))
            try:
                self.assertTrue(draining.wait(8))
                self.assertFalse(s.journal.live(row))
                self.assertFalse(task.done())
            finally:
                finish.set()
            item, = task.result(timeout=8)["items"]
            s.close()
        self.assertEqual(self.batch.progress(), (1, 0))
        self.assertEqual((item["phase"], item["returned"]), ("stopped", 1))

    def test_old_observation_and_invalid_report(self):
        s = self.s
        row = self.grant()
        s.withdraw(row.id)
        new = self.grant()
        key = digest("record")
        meta = self.folder/"meta.json"
        report = self.folder/"verification-report.json"
        report.write_text(json.dumps(dict(verdict="PASS", integrity_passed=True,
            task_passed=True, verifiedCapsule=key, automaticDeliveryCheck=True)))
        meta.write_text(json.dumps(dict(status="completed", capsule=dict(integrity=digest("other")))))
        with self.assertRaises(ValueError):
            s.journal.observe(new, self.batch)
        meta.write_text(json.dumps(dict(status="completed", capsule=dict(integrity=key))))
        self.assertFalse(s.journal.observe(row, self.batch))
        self.assertEqual(s.journal.current(row.id), new)
        self.assertTrue(s.journal.observe(new, self.batch))
        self.assertFalse(s.journal.observe(new, self.batch))
        s.withdraw(new.id)
        self.assertFalse(s.journal.live(new))
        self.assertEqual(s.journal.current(row.id).returned, 1)

    def test_reopen_old_stop_and_restart(self):
        s = self.s
        s.start()
        self.assertFalse(s.journal.exists())
        self.assertNotIn("watch", s.current.info)
        row = self.grant()
        s.withdraw(row.id)
        newer = self.grant()
        with self.assertRaises(ValueError):
            s.stop(stop_body(s, row))
        self.assertFalse(s.journal.update(row, "returned", 1))
        self.assertTrue(s.journal.live(newer))
        other = desk(self.desktop, NS(digest=digest("different kit")))
        with mock.patch.object(other, "_launch") as start:
            other.start()
            other.worker.join(8)
            other.close()
            start.assert_not_called()
        item, = other.listing()["items"]
        self.assertEqual(set(item), {"id", "title", "revision", "orders", "returned", "phase"})
        self.assertEqual(item["phase"], "attention")
        s.withdraw(row.id)
        self.assertEqual(s.journal.current(row.id).phase, "stopped")

    def test_lease_and_live_scope(self):
        data = self.batch.data
        (data/".running").touch()
        with cw._claim(data):
            with self.assertRaises(BlockingIOError), cw._claim(data):
                self.fail("overlap")
        with cw._claim(data):
            row = self.grant()
            window = cw.Window(self.s.journal, row, self.batch, lambda: True)
            self.assertTrue(window.ready(next(iter(self.batch.orders))))
            self.assertFalse(window.ready("g-ffffffffff"))
            self.assertFalse(window.ready())
            restored = cw.Window(self.s.journal, row, self.batch, lambda: True)
            self.assertTrue(restored.ready())
            (data/"work/DELIBERATIONS_REVOKED").touch()
            self.assertFalse(restored.ready())


class Installed(qa.Commission):
    test_unedited_page_break = test_resume_until_receipts = None

    def prepare(self):
        self.project({"note.txt": "云朵\n".encode()})
        self.request()
        (self.f.data/".running").touch(mode=0o600)
        fg = self.service.workspace
        fg.personal, fg.session = False, "b"*32
        fg.authorize = self.f.manager.check
        self.fg = cp.Supervisor(fg, NS(plan=self.plan))
        offer = self.fg.offer()["offer"]
        self.assertEqual((offer["orders"], offer["unfinished"]), (1, 1))
        self.body = dict(session=fg.session, preview=offer["preview"])
        self.ticket = (self.folder/"order-1.json").read_bytes()
        self.ledger = pc.mandates(self.f.data)
        self.assertEqual(list(self.ledger), [self.gid])
        self.s = desk(self.desktop, self.seal)
        self.addCleanup(self.s.close)

    def issue(self):
        self.fg.handoff(self.body)
        self.service.engine.close()
        self.f.close()
        self.row = self.s.journal.current(self.plan["id"])
        self.assertTrue(self.s.journal.live(self.row))

    def same_order(self):
        self.assertEqual(self.remaining(), 0)
        self.assertEqual(pc.mandates(self.f.data), self.ledger)
        self.assertEqual((self.folder/"order-1.json").read_bytes(), self.ticket)
        self.assertFalse((self.folder/"acceptance.json").exists())

    def wait_file(self, path, supervisor):
        from time import monotonic, sleep
        deadline = monotonic()+90
        while not path.is_file():
            if not supervisor.worker.is_alive():
                self.fail(str(supervisor.listing()))
            self.assertLess(monotonic(), deadline)
            sleep(.04)

    def test_stop_after_checkout_and_foreground(self):
        from . import work_site
        self.prepare()
        self.issue()
        uid = json.loads(self.ticket)
        checkout = qa.text_programs.location(self.profile)/"engineer"/(uid+".order")
        with work_site.command(self.f.data, self.gid):
            self.s.start()
            self.wait_file(checkout, self.s)
            with self.assertRaises(BlockingIOError), cw._claim(self.f.data):
                self.fail("second project queue")
            result = self.s.stop(stop_body(self.s, self.row))
        self.s.close()
        self.assertEqual(result["items"][-1]["phase"], "stopped")
        self.assertFalse(self.s.worker.is_alive())
        with cw._claim(self.f.data):
            self.restart()
            self.same_order()
            self.assertFalse((self.folder/"development-stop.json").exists())
            self.assertFalse((self.folder/"development-paused").exists())
            self.assertEqual(self.f.send()[1]["id"], self.gid)
            self.same_order()

    def test_revoked_and_paused_before_handoff(self):
        self.prepare()
        for name in ("DEVELOPMENT_REVOKED", "DELIBERATIONS_REVOKED"):
            marker = self.f.work/name
            marker.touch()
            with self.assertRaises((ValueError, qa.test_work_order.Refusal)):
                self.fg.handoff(self.body)
            marker.unlink()
        self.f.host.control(self.gid, "pause")
        self.assertIsNone(self.fg.offer()["offer"])
        with self.assertRaises(ValueError):
            self.fg.handoff(self.body)
        self.assertIsNone(self.s.journal.current(self.plan["id"]))
        self.same_order()

    def test_reappointed_seat(self):
        from members.office import change_office, office
        from . import work_site
        self.prepare()
        self.addCleanup(self.s.withdraw, self.plan["id"])
        manager = self.f.manager
        mandate = manager.mandate(self.gid)
        member = mandate["team"]["engineering"]["holder"]
        registry = manager.registry
        for action, extra in (("release", {}), ("appoint", dict(seatId="core.engineering"))):
            change_office(registry, member, dict(action=action, requestId="zm07-"+action,
                          version=office(registry, member)["version"], **extra), authorize=manager.check)
        self.assertFalse(manager.current(mandate))
        with self.assertRaises(ValueError):
            work_site.Site(self.f.data, self.gid)
        self.same_order()
        self.assertFalse(list((self.inbox/"engineering-requests").glob("*.candidate")))
        with self.assertRaises(ValueError):
            self.fg.handoff(self.body)

    def test_restart_after_candidate(self):
        self.prepare()
        self.issue()
        candidate = self.inbox/"engineering-requests"/(json.loads(self.ticket)+".candidate")
        self.s.start()
        self.wait_file(candidate, self.s)
        self.s.close()
        signed = candidate.read_bytes()
        self.assertTrue(self.s.journal.live(self.row))
        self.same_order()
        fresh = desk(self.desktop, self.seal)
        self.addCleanup(fresh.close)
        fresh.start()
        self.wait_file(self.folder/"trial-1.json", fresh)
        fresh.withdraw(self.row.id)
        fresh.close()
        self.assertFalse(fresh.worker.is_alive())
        self.assertEqual(fresh.journal.current(self.row.id).phase, "stopped")
        self.assertEqual(candidate.read_bytes(), signed)
        self.assertEqual(list(candidate.parent.glob("*.candidate")), [candidate])
        self.same_order()

    def test_new_order_invalidates_preview(self):
        from base64 import b64encode
        from hashlib import sha256
        from . import work_order
        from .development import Development
        from .local_project import _publish, open_project
        from .office import bind_discussions, bind_office
        from .project_routes import dispatch
        from .project_shelf import Shelf
        raw = "云朵和小雨".encode()
        shelf = Shelf(self.profile, "a"*32, lambda: True)
        shelf.programs = self.people
        form = dict(title="两单", orders=2, **self.people, files=[
            dict(path="two.txt", size=len(raw), sha256=sha256(raw).hexdigest())])
        plan = shelf.preview(form)
        data = shelf.create(form, plan["preview"], [b64encode(raw).decode()])
        policy = work_order.configuration(self.people["engineer"], self.people["reviewer"], 2)
        work = data/"work"
        host = open_project(work, data/"samples", work_order.OBJECTIVE,
                            organization=data/"organization", development=policy)
        self.addCleanup(host.close)
        host.trusted_reviewer = self.people["reviewer"]
        host.rehearsal, host.approved_objective = False, None
        host.workbench.trial = self.seal
        authority = dict(reviewer=host.trusted_reviewer, manageSeats=host.scope,
                         deliberations=host.scope, rehearsal=False,
                         development=dict(scope=host.scope, policy=policy))
        _publish(work/"authority.json", authority)
        bind_office(host, authority)
        bind_discussions(host, authority, create=True)
        manager = Development(host, authority, None, create=True)
        manager.queue.publish = lambda event: None
        _publish(work/".owner", "test"*10)
        shelf.mark_started(plan["id"])
        started = NS(host=host, desktop=self.desktop, personal=False, session="b"*32,
                     authorize=manager.check, retiring=False)
        prior = NS(data=data, plan=plan)
        roles = qa.text_service.Service(started, prior, publish=lambda event: None)
        self.addCleanup(roles.engine.close)
        host.workbench.text_service = roles
        supervisor = cp.Supervisor(started, prior)
        for i, text in enumerate((qa.ASK, "把「小雨」改成「大雨」"), 1):
            code, view, _ = dispatch(host, "/api/stage-e/goals", dict(text=text, requestId=f"test-{i}"))
            self.assertEqual(code, 200, view)
            offer = supervisor.offer()["offer"]
            self.assertEqual((offer["orders"], offer["unfinished"]), (i, i))
            if i == 1:
                old = dict(session=started.session, preview=offer["preview"])
        self.assertNotEqual(old["preview"], offer["preview"])
        with self.assertRaises(ValueError):
            supervisor.handoff(old)
        self.assertIsNone(supervisor.journal.current(plan["id"]))
        self.assertEqual(len(pc.mandates(data)), 2)
        self.assertEqual(shelf.inspect(plan["id"])["remaining"], 0)

    def test_abrupt_parent_exit(self):
        """Linux pidfd observes our worker without sending a signal to that worker."""
        import os
        import select
        import signal
        import subprocess
        import sys
        from time import monotonic, sleep

        self.prepare()
        self.issue()
        candidate = self.inbox/"engineering-requests"/(json.loads(self.ticket)+".candidate")
        trace = self.profile.parent/"child-trace.json"
        helper = ("from stage_e.test_continued_authority_qa import _desktop_parent;"
                  "import sys;_desktop_parent(*sys.argv[1:])")
        with subprocess.Popen([sys.executable, "-B", "-c", helper, str(self.profile),
                               str(self.seal.root), str(trace)], stdin=subprocess.DEVNULL) as parent:
            try:
                deadline = monotonic()+120
                while not candidate.is_file():
                    self.assertIsNone(parent.poll(), "desktop exited before candidate")
                    self.assertLess(monotonic(), deadline)
                    sleep(.025)
                pid, scratch = json.loads(trace.read_bytes())
                self.assertNotEqual(pid, parent.pid)
                fd = os.pidfd_open(pid)
                self.addCleanup(os.close, fd)
                self.assertFalse(select.select([fd], [], [], 0)[0])
                with self.assertRaises(BlockingIOError), cw._claim(self.f.data):
                    self.fail("overlapping lease")
                before = candidate.read_bytes()
                parent.kill()
                self.assertEqual(parent.wait(timeout=10), -signal.SIGKILL)
            finally:
                if parent.poll() is None:
                    parent.terminate()
                    parent.wait(timeout=15)
        self.assertEqual(select.select([fd], [], [], 120)[0], [fd], "orphan did not exit")
        # A killed desktop cannot unwind its empty TemporaryDirectory.
        scratch = Path(scratch)
        self.assertEqual(scratch.parent, Path("/tmp"))
        self.assertTrue(scratch.name.startswith("zhan-continued-"))
        if scratch.exists():
            scratch.rmdir()
        with cw._claim(self.f.data):
            self.assertTrue(self.s.journal.live(self.row))
            self.assertEqual(candidate.read_bytes(), before)
            self.same_order()
        checkpoint = self.folder/"trial-1.json"
        if checkpoint.exists():
            checkpoint = self.inbox/"trial-requests"/(json.loads(checkpoint.read_bytes())+".decision")
        self.assertFalse(checkpoint.exists())
        self.s.start()
        self.wait_file(checkpoint, self.s)
        self.s.withdraw(self.row.id)
        self.s.close()
        self.assertFalse(self.s.worker.is_alive())
        self.assertEqual(self.s.journal.current(self.row.id).phase, "stopped")
        self.assertEqual(candidate.read_bytes(), before)
        self.assertEqual(list(candidate.parent.glob("*.candidate")), [candidate])
        self.same_order()


def _desktop_parent(profile, kit, trace):
    """Own a real Supervisor in a disposable process. Record only our Popen child."""
    import subprocess
    profile, kit = Path(profile), Path(kit)
    seal = qa.ProjectSeal(kit, (kit/"manifest.json").read_bytes())
    s = desk(NS(profile=profile, owner=digest(personal_space._sealed(profile))), seal)
    popen = subprocess.Popen
    def tracked(args, **kwargs):
        child = popen(args, **kwargs)
        Path(trace).write_text(json.dumps([child.pid, str(kwargs["cwd"])]))
        return child
    with mock.patch.object(cp.subprocess, "Popen", tracked):
        s.start()
        s.worker.join()
