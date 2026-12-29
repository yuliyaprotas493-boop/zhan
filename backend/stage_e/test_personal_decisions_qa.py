"""Independent process-loss and competing-terminal checks on disposable projects only.

At f7994c68, a crash publishing the successor left the committed mandate unavailable.
Two simultaneous settlement commands also authorized the same receipt twice.
"""
from contextlib import closing
from multiprocessing import get_context
import os
from pathlib import Path
from unittest import TestCase, mock

from batch2_protocol import digest
from verification import project_review
from . import development_intake, engineering, owner_return, planner
from . import test_engineering_acceptance as setup_only
from .project_verification import verify


def _send_interrupted(data, operator_parent, gid, payload, kernel, runtime, after):
    from . import execution
    planner.KERNEL_BIN, planner.RUNTIME_BIN = kernel, runtime
    execution.RUNTIME_BIN = runtime
    f = setup_only.EngineeringAcceptance()
    f.data = data
    f.author = engineering.Operator(operator_parent/"engineer", "engineer")
    f.reviewer = engineering.Operator(operator_parent/"reviewer", "reviewer")
    link = os.link

    def cut(src, dst, *args, **kwargs):
        if Path(dst).name == "mandate.json":
            if after:
                link(src, dst, *args, **kwargs)
            os._exit(91)  # leave exactly the application's own staging file
        return link(src, dst, *args, **kwargs)

    host = f.open_host(data/"work")
    with mock.patch.object(os, "link", side_effect=cut):
        owner_return.decide(host.changes, gid, payload)


def _settle(data, gid, operator_home, ref, tested, first_in_signer, resume, calls, entered, result):
    op = engineering.Operator(operator_home, "reviewer")
    original = op.authorize

    def counted(site, request):
        with calls.get_lock():
            calls.value += 1
            first = calls.value == 1
        if first:
            first_in_signer.set()
            if not resume.wait(10):
                raise TimeoutError("second terminal did not finish")
        return original(site, request)

    with mock.patch.object(op, "authorize", side_effect=counted):
        try:
            entered.set()
            result.send(project_review.settle(data, gid, op, ref, tested))
        except BlockingIOError:
            result.send("busy")


class PersonalDecisionsQA(TestCase):
    def setUp(self):
        # Only the throw-away project, two test operators and no-model guard are reused.
        self.f = f = setup_only.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.ctx = get_context("spawn")
        self.goal = gid = f.host.submit_text("把 one.txt 内容替换成 red。", request_id="qa-red")["id"]
        queue = f.host.changes.queue
        queue._step(gid)
        revision = f.home/"edit"
        order = engineering.checkout(f.data, gid, f.author, revision)
        (revision/"one.txt").write_text("red\n")
        notes = dict(understanding="改为红色", rationale="按照需求替换内容", acceptance=["第一行是 red"])
        engineering.submit(f.data, gid, f.author, digest(order), revision, notes)
        queue._step(gid)
        tested = f.home/"checked"
        ref, _ = project_review.inspect(f.data, gid, f.reviewer, f.src, tested)
        self.review = f.data, gid, f.reviewer, ref, tested
        value = (tested/"one.txt").read_text()
        self.assertEqual(value, "red\n")
        log = f.home/"observed.log"
        log.write_text(repr(value))
        project_review.decide(*self.review, "pass", "临时文件内容恰好是 red 和换行。", ["逐字比对"], [log])
        queue._step(gid)
        f.host.advance(gid)

    def start(self, target, *args):
        child = self.ctx.Process(target=target, args=args)
        child.start()
        def cleanup():
            if child.is_alive():
                child.kill()
            child.join()
        self.addCleanup(cleanup)
        return child

    def test_competing_settlements(self):
        """One stalled reviewer terminal resumes while another runs settle on the same receipt."""
        first_in_signer, resume = self.ctx.Event(), self.ctx.Event()
        calls = self.ctx.Value("i", 0)
        data, gid, reviewer, ref, tested = self.review
        args = (data, gid, reviewer.home, ref, tested, first_in_signer, resume, calls)
        first, send_first = self.ctx.Pipe(duplex=False)
        second, send_second = self.ctx.Pipe(duplex=False)
        for conn in (first, second, send_first, send_second):
            self.addCleanup(conn.close)
        first_entered = self.ctx.Event()
        one = self.start(_settle, *args, first_entered, send_first)
        self.assertTrue(first_in_signer.wait(10))
        entered = self.ctx.Event()
        two = self.start(_settle, *args, entered, send_second)
        self.assertTrue(entered.wait(5))
        two.join(2)
        resume.set()
        for proc in (one, two):
            proc.join(10)
            self.assertEqual(proc.exitcode, 0)
        self.assertEqual(len(list((self.f.work/"private/review-requests").glob("*.sig"))), 1)
        self.assertEqual(calls.value, 1, "one original must lead to at most one authorization")
        self.assertEqual(first.recv(), (True, 1))
        self.assertIn(second.recv(), ("busy", (True, 0)))
        with mock.patch.object(reviewer, "authorize", side_effect=AssertionError("re-signed")):
            self.assertEqual(project_review.settle(*self.review), (True, 0))

    def test_crash_before_successor_mandate_link(self):
        self.check_crash(after=False)

    def test_crash_after_successor_mandate_link(self):
        self.check_crash(after=True)

    def check_crash(self, *, after):
        f, gid = self.f, self.goal
        project_review.settle(*self.review)
        capsule = f.host.advance(gid)["capsuleIntegrity"]
        verify(f.host, gid, refresh=True)
        payload = dict(capsuleSha256=capsule, action="revise", reason="保留 red，再加一句说明。")
        child = self.start(_send_interrupted, f.data, f.home, gid, payload, planner.KERNEL_BIN, planner.RUNTIME_BIN, after)
        child.join(15)
        self.assertEqual(child.exitcode, 91)
        with closing(development_intake._db(f.host.changes, read_only=True)) as db:
            successor, mandate = db.execute("""SELECT successor, mandate FROM development_returns
                JOIN development_orders ON successor=development_orders.goal
                WHERE development_returns.goal=?""", (gid,)).fetchone()
            self.assertEqual(db.execute("SELECT count(*) FROM development_orders").fetchone(), (2,))
        stage = f.host.workbench.gdir(successor)
        self.assertEqual((stage/"mandate.json").exists(), after)
        entries = {path.name for path in stage.iterdir()} - {".command.lock"}
        with self.subTest("only published work may remain in the goal directory"):
            self.assertEqual(entries, {"mandate.json"} if after else set())
        reopened = f.open_host(f.work)
        folder = reopened.workbench.gdir(successor)
        self.assertTrue((folder/"mandate.json").is_file(), [p.name for p in folder.iterdir()])
        self.assertEqual(digest(["mandate",reopened.changes.mandate(successor)]), mandate)
        replay = owner_return.decide(reopened.changes, gid, payload)
        self.assertEqual(replay["projectDelivery"]["ownerReturn"]["nextGoal"], successor)
        reopened.changes.queue._step(successor)
        revision = f.home/"recovered"
        order = engineering.checkout(f.data, successor, f.author, revision)
        self.assertEqual((revision/"one.txt").read_bytes(), b"red\n")
        self.assertEqual(order["afterReturn"]["reason"], payload["reason"])
        self.assertEqual(order["afterReturn"]["goal"], gid)
        self.assertEqual(order["mandate"], digest(reopened.changes.mandate(successor)))
        with closing(development_intake._db(reopened.changes, read_only=True)) as db:
            self.assertEqual(set(db.execute("SELECT goal FROM development_orders")), {(gid,), (successor,)})
            self.assertEqual(list(db.execute("SELECT goal,successor FROM development_returns")), [(gid, successor)])


class SignedReplayQA(TestCase):
    """At 4836aae3, an identical or conflicting retry signed again before the worker read the inbox."""

    def setUp(self):
        self.f = f = setup_only.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.goal = gid = f.host.submit_text("把 two.txt 改成 blue。", request_id="qa-blue")["id"]
        f.host.changes.queue._step(gid)
        self.revision = f.home/"edit-blue"
        order = engineering.checkout(f.data, gid, f.author, self.revision)
        (self.revision/"two.txt").write_bytes(b"blue\n")
        self.submit_args = f.data, gid, f.author, digest(order), self.revision
        self.notes = dict(understanding="替换内容", rationale="按要求写入颜色", acceptance=["唯一一行是 blue"])

    def check_replay(self, person, files, repeat, conflict, original):
        from batch2_protocol import Refusal
        saved = [path.read_bytes() for path in files]
        with self.subTest("identical request"), mock.patch.object(
                person, "authorize", wraps=person.authorize) as signing:
            self.assertEqual(repeat(), original)
            self.assertEqual(signing.call_count, 0, "a saved signature must be checked before reauthorization")
        self.assertEqual([path.read_bytes() for path in files], saved)
        with self.subTest("conflicting request"), mock.patch.object(
                person, "authorize", wraps=person.authorize) as signing:
            with self.assertRaises((ValueError, Refusal)):
                conflict()
            self.assertEqual(signing.call_count, 0, "a saved signature must be checked before reauthorization")
        self.assertEqual([path.read_bytes() for path in files], saved)

    def test_repeat_submission_before_worker_consumes_it(self):
        f = self.f
        def repeat():
            return engineering.submit(*self.submit_args, self.notes)
        original = repeat()
        def conflict():
            (self.revision/"two.txt").write_bytes(b"green\n")
            return repeat()
        order = self.submit_args[3]
        files = [f.author.home/(order+".submission"),
                 f.work/"private/engineering-requests"/(order+".candidate")]
        self.check_replay(f.author, files, repeat, conflict, original)

    def test_repeat_decision_before_worker_consumes_it(self):
        f = self.f
        engineering.submit(*self.submit_args, self.notes)
        f.host.changes.queue._step(self.goal)
        tested = f.home/"checked-blue"
        audit = f.data, self.goal, f.reviewer
        ref, _ = project_review.inspect(*audit, f.src, tested)
        actual = (tested/"two.txt").read_bytes()
        self.assertEqual(actual, b"blue\n")
        log = f.home/"blue.log"
        log.write_text(repr(actual))
        def repeat(decision="pass"):
            return project_review.decide(*audit, ref, tested, decision, "实际为 blue 和换行。",
                                         ["核对临时文件的完整字节"], [log])
        original = repeat()
        files = [base/(prefix+suffix)
                 for base, prefix in ((f.reviewer.home/ref, "trial"), (f.work/"private/trial-requests", ref))
                 for suffix in (".evidence", ".decision")]
        self.check_replay(f.reviewer, files, repeat, lambda: repeat("revise"), original)
