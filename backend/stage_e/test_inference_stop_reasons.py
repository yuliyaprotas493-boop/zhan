"""Isolated failures with disposable test roles. No model or production orders."""
from argparse import Namespace
from pathlib import Path
import runpy
import signal
import subprocess
import sys
from unittest import TestCase, mock

from verification import project_review
from . import engineering, offline_inference as local
from .offline_inference import InferenceStopped, StopReason

PRIVATE = "/保密路径/原始答复"
LOG = (b"common_perf_print: total time = 10 ms / 15 tokens\n"
       b"common_perf_print: prompt eval time = 5 ms / 10 tokens")


class InferenceStopReasons(TestCase):
    def setUp(self):
        self.req = local.request("system", PRIVATE, {"type": "object"}, 5)
        self.assets = dict(binary=PRIVATE, model=PRIVATE, fingerprint=local.FINGERPRINT)
        self.verify = self.enterContext(mock.patch.object(local, "verify", return_value=self.assets))
        self.launch = self.enterContext(mock.patch.object(subprocess, "Popen"))
        self.kill = self.enterContext(mock.patch.object(local.os, "killpg"))
        self.proc = self.launch.return_value
        self.proc.pid = 123
        self.proc.returncode = self.proc.poll.return_value = 0
        self.proc.communicate.return_value = (PRIVATE.encode(), LOG)
        self.current = mock.Mock(return_value=True)

    def run_engine(self):
        call = local.generate if self.req["context"] == local.CONTEXT else local.generate_review
        return call(PRIVATE, self.req, current=self.current)

    def tearDown(self):
        self.launch.assert_called_once()
        self.assertFalse(Path(self.launch.call_args.kwargs["env"]["HOME"]).exists())

    def stopped(self, reason):
        with self.assertRaises(InferenceStopped) as raised:
            self.run_engine()
        self.assertIs(raised.exception.reason, reason)
        self.assertNotIn(PRIVATE, str(raised.exception))

    def pending(self):
        self.proc.poll.return_value = None
        self.proc.communicate.side_effect = [subprocess.TimeoutExpired(PRIVATE, .75), (b"", b"")]

    def assert_reaped(self):
        self.kill.assert_called_once_with(self.proc.pid, signal.SIGKILL)
        self.assertEqual(self.proc.communicate.call_args_list, [mock.call(timeout=.75), mock.call()])

    def test_timeout_after_extended_window(self):
        self.req["context"] = 8192
        self.pending()
        with mock.patch.object(local, "monotonic", side_effect=[0, 2*local.TIMEOUT+1]):
            self.stopped(StopReason.TIMEOUT)
        self.current.assert_called_once()
        self.assert_reaped()

    def test_exit_during_cleanup_preserves_timeout(self):
        self.pending()
        self.kill.side_effect = ProcessLookupError(PRIVATE)
        with mock.patch.object(local, "monotonic", side_effect=[0, local.TIMEOUT+1]):
            self.stopped(StopReason.TIMEOUT)
        self.assert_reaped()

    def test_authority_denied(self):
        self.pending()
        self.current.side_effect = [True, False]
        self.stopped(StopReason.AUTHORITY)
        self.assert_reaped()

    def test_failed_live_check_still_cleans_up(self):
        self.pending()
        self.current.side_effect = [True, FileNotFoundError(PRIVATE)]
        self.stopped(StopReason.AUTHORITY)
        self.assert_reaped()

    def test_launch_failed(self):
        self.launch.side_effect = OSError(PRIVATE)
        self.stopped(StopReason.PROCESS)
        self.kill.assert_not_called()

    def test_failed_exit(self):
        self.proc.returncode = 1
        self.stopped(StopReason.PROCESS)
        self.kill.assert_not_called()

    def test_engine_changed(self):
        self.verify.side_effect = [self.assets, ValueError(PRIVATE)]
        self.stopped(StopReason.OUTPUT)

    def test_oversize_answer(self):
        self.proc.communicate.return_value = (b"x"*131073, LOG)
        self.stopped(StopReason.OUTPUT)

    def test_missing_meter(self):
        self.proc.communicate.return_value = (b"{}", PRIVATE.encode())
        self.stopped(StopReason.ACCOUNTING)

    def test_over_budget_meter(self):
        self.req["tokens"] = 4
        self.stopped(StopReason.ACCOUNTING)

    def test_raw_answer_preserved_for_later_validation(self):
        self.req["context"] = 8192
        self.proc.communicate.side_effect = [subprocess.TimeoutExpired(PRIVATE, .75), (PRIVATE.encode(), LOG)]
        with mock.patch.object(local, "monotonic", side_effect=[0, local.TIMEOUT+1, local.TIMEOUT+2]):
            result = self.run_engine()
        self.assertEqual(result["raw"], PRIVATE)
        self.assertEqual(result["counts"], dict(prompt=10, completion=5, total=15))
        self.assertEqual(self.current.call_count, 2)
        self.kill.assert_not_called()


class ReviewCommand(TestCase):
    def test_deadlines_do_not_rewrite_the_plan(self):
        from verification.engineering_judgement import timeouts
        contexts = (local.CONTEXT, *local.REVIEW_CONTEXTS)
        plan = {"requests": [{"context": n} for n in contexts]}
        self.assertEqual(timeouts(plan), [780, 1560, 2340, 3120])
        self.assertEqual(plan, {"requests": [{"context": n} for n in contexts]})
        self.assertRaises(ValueError, local.timeout_seconds, 0)

    def test_addendum_has_its_own_window_and_no_retry_time(self):
        from .test_addendum_qa import AddendumQA
        case = AddendumQA()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.prepare()
        view = case.read()
        self.assertEqual(view["inferenceTimeoutSeconds"], [local.timeout_seconds(view["maxTotal"])])
        case.generate.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            case.read(**case.auth)
        self.assertEqual(case.read()["inferenceTimeoutSeconds"], [])
        case.generate.assert_called_once()

    def test_real_child_reaped_and_claim_retained(self):
        # A disposable signed trial and an inert local child, never an inference engine.
        from .test_review_meter_qa import ReviewMeterQA
        run = runpy.run_path(str(Path(__file__).resolve().parents[2]/"scripts/zhan_project.py"))["run"]
        generate = local.generate
        fix = ReviewMeterQA()
        self.addCleanup(fix.doCleanups)
        fix.setUp()
        data, goal, operator, ref, tested, methods, logs, checks = fix.args
        args = Namespace(action="review-plan", data=data, goal=goal, home=operator.home, trial=ref,
                         tested=tested, method=methods, log=logs, checks=checks, engine=fix.engine,
                         joint=False, limit=1, token_limit=4096, wait=1)
        self.assertEqual(run(args, None)["inferenceTimeoutSeconds"], [780])
        self.assertFalse(fix.claim.exists())
        popen = subprocess.Popen
        children = []

        def idle_child(command, **options):
            self.assertTrue(options["start_new_session"])
            child = popen([sys.executable, "-IB", "-c", "import signal; signal.alarm(20); signal.pause()"], **options)
            children.append(child)
            return child

        assets = dict(binary=str(fix.engine/"idle"), model=PRIVATE, fingerprint=local.FINGERPRINT)
        args.action = "judge"
        with mock.patch.object(local, "generate", generate), mock.patch.object(local, "verify", return_value=assets), \
             mock.patch.object(subprocess, "Popen", side_effect=idle_child), mock.patch.object(local, "TIMEOUT", 0):
            with self.assertRaises(SystemExit) as stopped:
                run(args, None)
        self.assertIn(StopReason.TIMEOUT.value, stopped.exception.code)
        self.assertNotIn(PRIVATE, stopped.exception.code)
        self.assertEqual([child.returncode for child in children], [-signal.SIGKILL])
        self.assertEqual({p.name for p in fix.claim.iterdir()}, {"plan.json"})
        args.action = "review-plan"
        view = run(args, None)
        self.assertTrue(view["replayOnly"])
        self.assertEqual((view["remainingCalls"], view["inferenceTimeoutSeconds"]), (0, []))
        args.action = "judge"
        with self.assertRaises(ValueError):
            run(args, None)
        fix.no_release()

    def test_only_fixed_reasons_reach_operator(self):
        run = runpy.run_path(str(Path(__file__).resolve().parents[2]/"scripts/zhan_project.py"))["run"]
        args = Namespace(home=None, data=None, goal=None, wait=1, trial=None, tested=None, method=None,
                         log=[], checks=None, engine=None, limit=1, token_limit=1, joint=False,
                         cite=[], observation=None, grant=None)
        self.enterContext(mock.patch.object(engineering, "Operator"))
        for args.action, name in (("judge", "adjudicate"), ("addendum-review", "addendum")):
            for reason in StopReason:
                with self.subTest(action=args.action, reason=reason):
                    failure = InferenceStopped(reason)
                    failure.args = (PRIVATE,)
                    with mock.patch.object(project_review, name, side_effect=failure) as call:
                        with self.assertRaises(SystemExit) as caught:
                            run(args, None)
                        call.assert_called_once()
                    message = caught.exception.code
                    self.assertIn(reason.value, message)
                    self.assertIn("核对原单占用", message)
                    self.assertIn("不得重发", message)
                    self.assertNotIn(PRIVATE, message)
            with mock.patch.object(project_review, name, side_effect=RuntimeError(PRIVATE)):
                with self.assertRaises(RuntimeError):
                    run(args, None)
