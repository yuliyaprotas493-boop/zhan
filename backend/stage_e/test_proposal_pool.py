"""Real Linux processes and advisory locks. No inference, budgets or installed engine."""
from contextlib import contextmanager
import fcntl
import multiprocessing
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
from uuid import uuid4

from batch2_protocol import Refusal
from . import proposal_call
from .offline_assets import CODER_FINGERPRINT, FINGERPRINT


def _child(address, engine, fingerprint, home, events):
    os.environ["HOME"] = str(home)

    class Stop:
        def wait(self, seconds):
            events.waiting.set()
            return events.stop.wait(seconds)

    def current(_):
        if events.revoke.is_set():
            raise Refusal("OWNER_GRANT_REVOKED")
        return not events.pause.is_set() and not events.stop.is_set()

    def publish(change):
        if change != {"goalId": "test"}:
            raise AssertionError("refresh event must not disclose any lock or other goal")
        if manager.queue.compute_wait == ("test", 1):
            if events.marked.is_set():
                raise AssertionError("duplicate wait notification")
            events.marked.set()
        elif manager.queue.compute_wait is None and events.marked.is_set() and not events.cleared.is_set():
            events.cleared.set()
        else:
            raise AssertionError("unexpected notification")

    def admitted(*args):
        # Stop before constructing even the first appointment or budget request.
        if getattr(manager.queue, "compute_wait", None) is not None:
            raise AssertionError("a waiter cannot start dispatch")
        events.entered.set()
        if not events.finish.wait(20):
            raise AssertionError("test did not release worker")
        if events.crash.is_set():
            os._exit(37)
        return SimpleNamespace(run=lambda: None)

    manager = SimpleNamespace(engine=engine, config={"engine": fingerprint}, current=current,
                              queue=SimpleNamespace(stopping=Stop(), publish=publish), wb=SimpleNamespace(gdir=lambda _: home))
    with mock.patch.object(proposal_call, "_cpu_address", return_value=address), \
            mock.patch.object(proposal_call, "ProposalCall", side_effect=admitted):
        infer = proposal_call.inference(manager, {"goal": "test"}, 1)
        try:
            infer("system", "request", {"type": "object", "properties": {}}, 10)
        except Refusal as exc:
            if str(exc) not in ("OWNER_GRANT_REVOKED", "INACTIVE_MANDATE"):
                raise
            events.cancelled.set()


@contextmanager
def _directory_lock(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


class ProposalPoolTests(TestCase):
    def setUp(self):
        self.address = "\0zhan.test." + uuid4().hex
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.a, self.b = self.root / "a", self.root / "b"
        self.a.mkdir()
        self.b.mkdir()
        self.ctx = multiprocessing.get_context("spawn")

    def launch(self, path, model):
        home = self.root / uuid4().hex
        home.mkdir()
        events = SimpleNamespace(**{k: self.ctx.Event() for k in
                                   "waiting stop pause revoke entered finish cancelled crash marked cleared".split()})
        child = self.ctx.Process(target=_child, args=(self.address, path, model, home, events))
        child.start()

        def cleanup():
            if child.is_alive():
                events.finish.set()
                events.stop.set()
                child.join(3)
            if child.is_alive():
                child.kill()
                child.join()

        self.addCleanup(cleanup)
        return child, events

    def test_cross_directory_model_and_process_exclusion_and_crash_release(self):
        first, a = self.launch(self.a, FINGERPRINT)
        self.assertTrue(a.entered.wait(8))
        self.assertFalse(a.marked.is_set())
        with self.assertRaises(BlockingIOError), _directory_lock(self.a):
            pass
        second, b = self.launch(self.b, CODER_FINGERPRINT)
        self.assertTrue(b.waiting.wait(8))
        self.assertTrue(b.marked.is_set())
        self.assertFalse(b.cleared.is_set())
        with _directory_lock(self.b):  # waiting for CPU must not claim the second engine
            self.assertFalse(b.entered.is_set())
        a.crash.set()
        a.finish.set()
        first.join(3)
        self.assertEqual(first.exitcode, 37)
        self.assertTrue(b.entered.wait(3))
        self.assertTrue(b.cleared.is_set())
        with _directory_lock(self.a):
            self.assertFalse(b.cancelled.is_set())
        b.finish.set()
        second.join(3)
        self.assertEqual(second.exitcode, 0)

    def test_held_review_lock_does_not_starve_another_engine(self):
        with _directory_lock(self.a):
            first, a = self.launch(self.a, CODER_FINGERPRINT)
            self.assertTrue(a.waiting.wait(8))
            self.assertTrue(a.marked.is_set())
            second, b = self.launch(self.b, FINGERPRINT)
            self.assertTrue(b.entered.wait(8))
            a.stop.set()
            first.join(2)
            self.assertTrue(a.cancelled.is_set())
            self.assertTrue(a.cleared.is_set())
            self.assertFalse(a.entered.is_set())
            with self.assertRaises(BlockingIOError), _directory_lock(self.a):
                pass
            b.finish.set()
            second.join(3)
            self.assertEqual(second.exitcode, 0)

    def test_pause_or_revoke_a_waiter_never_admits_it(self):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as held:
            held.bind(self.address)
            waiting = [self.launch(self.a, FINGERPRINT), self.launch(self.b, CODER_FINGERPRINT)]
            for _, signals in waiting:
                self.assertTrue(signals.waiting.wait(8))
            waiting[0][1].pause.set()
            waiting[1][1].revoke.set()
            for child, signals in waiting:
                child.join(3)
                self.assertEqual(child.exitcode, 0)
                self.assertTrue(signals.cancelled.is_set())
                self.assertTrue(signals.marked.is_set())
                self.assertTrue(signals.cleared.is_set())
                self.assertFalse(signals.entered.is_set())

    def test_identity_is_per_effective_user(self):
        with mock.patch.object(os, "geteuid", return_value=101):
            first = proposal_call._cpu_address()
        with mock.patch.object(os, "geteuid", return_value=102):
            second = proposal_call._cpu_address()
        self.assertTrue(first.startswith("\0"))
        self.assertNotEqual(first, second)
