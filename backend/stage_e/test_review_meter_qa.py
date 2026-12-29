"""Black-box acceptance for accounting an unsealed local review, using disposable actors only."""
from contextlib import contextmanager
import fcntl
import os
from unittest import TestCase, mock

from batch2_protocol import Refusal
from verification import engineering_judgement as audit, project_review as reviews
from verification.review_sources import checksum, encode, parse
from verification.test_engineering_judgement import receipt
from . import test_work_order, work_order

REFUSED = (ValueError, Refusal, OSError)


def answer(**changes):
    data = dict(decision="无法判断", basis="据"*106, counterexample="例"*39)
    data.update(changes)
    return encode(data).decode() + " [end of text]\n\n"


@contextmanager
def altered(path, data):
    previous = path.read_bytes() if path.exists() else None
    try:
        if data is None:
            path.unlink()
        else:
            path.write_bytes(data)
        yield
    finally:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(previous)


class ReviewMeterQA(TestCase):
    def setUp(self):
        f = self.case = test_work_order.Issued()
        self.addCleanup(f.doCleanups)
        f.initialize({"engineer": "gpt", "reviewer": work_order.LOCAL_REVIEW})
        ref = f.pending()
        self.local = f.reviewer.home / ref
        self.remote = f.work / "private/trial-requests" / ref
        self.engine = f.base / "engine"
        self.engine.mkdir()
        checks = f.base / "criteria.txt"
        checks.write_text("判据\n常量已更换。\n实测\n对照旧版与本版返回值。")
        self.args = (*f.audit, ref, f.tested, ["读取列表文件"], [f.log], checks)
        self.trial = self.remote.with_suffix(".json").read_bytes()
        self.plan = audit.prepare(self.trial, checks.read_text(), whole=True)
        self.claim = f.reviewer.home / ("engineering-" + self.plan["order"])
        self.result = self.claim / "1.json"
        self.copies = self.paths(".nonconforming")
        self.enterContext(mock.patch.object(audit.assets, "verify",
                                            return_value={"fingerprint": audit.assets.FINGERPRINT}))
        for method in ("generate", "generate_review"):
            guard = self.enterContext(mock.patch.object(audit.local, method,
                                                       side_effect=AssertionError("unexpected inference")))
            self.addCleanup(guard.assert_not_called)

    def paths(self, suffix):
        return self.local / ("trial" + suffix), self.remote.with_suffix(suffix)

    def interrupt(self, *, segmented=False, **fields):
        """Let the original judge claim its own slot, publish assignments and fail on length."""
        def generate(*args, **kwargs):
            return dict(receipt(*args, **kwargs), raw=answer(**fields))

        if segmented:
            plan = audit.prepare(self.trial, self.args[-1].read_text())
            self.enterContext(mock.patch.object(audit, "plan_for", return_value=plan))
        with mock.patch.object(audit.local, "generate", side_effect=generate) as cpu:
            with self.assertRaisesRegex(ValueError, "缺少明确审阅结果"):
                reviews.adjudicate(*self.args, engine=self.engine, limit=1)
            cpu.assert_called_once()
        self.assertEqual(parse((self.claim / "plan.json").read_bytes())["protocol"],
                         audit.SEGMENTED if segmented else audit.WHOLE)
        self.saved = self.result.read_bytes()
        self.sha = checksum(self.saved)
        left, right = self.paths(".assigned")
        self.assertEqual(left.read_bytes(), right.read_bytes())
        self.no_release()

    def account(self, sha=None, args=None):
        return reviews.account_review(*(args or self.args), engine=self.engine,
                                      receipt_sha256=self.sha if sha is None else sha)

    def no_release(self):
        self.assertFalse((self.claim / "complete").exists())
        for suffix in (".context", ".context-final", ".decision", ".evidence", ".assigned-joint"):
            for path in self.paths(suffix):
                self.assertFalse(path.exists(), path.name)
        for name in ("meta", "decision-1", "approved-plan", "order-2"):
            self.assertFalse((self.case.folder / (name + ".json")).exists())

    def denied(self, **kwargs):
        with self.assertRaises(REFUSED):
            self.account(**kwargs)
        for path in self.copies:
            self.assertFalse(path.exists())
        self.assertEqual(self.result.read_bytes(), self.saved)

    def test_once_only_restart_and_no_route_to_work(self):
        from .work_site import Site
        self.interrupt()
        f = self.case
        f.queue._step(f.goal)
        self.assertNotIn("reviewUsage", f.host.view(f.goal)["development"])
        originals = {p: p.read_bytes() for p in (self.result, self.claim / "plan.json",
                     self.local / "review-input.json", *self.paths(".assigned"))}
        row = self.account()
        self.assertEqual((row["status"], row["decision"], row["remainingCalls"]),
                         ("nonconforming", "unknown", 0))
        usage = row["usage"]
        self.assertEqual((usage["calls"], usage["total"], usage["elapsedMs"]), (1, 500, 90))
        local, remote = self.copies
        notice = local.read_bytes()
        self.assertEqual(remote.read_bytes(), notice)
        document = parse(notice)
        work_order.verify(f.reviewer.person, document["record"], document["signature"])
        f.close()
        f.open()
        self.assertEqual(self.account(), row)
        for p in self.copies:
            self.assertEqual(p.read_bytes(), notice)
        for p, raw in originals.items():
            self.assertEqual(p.read_bytes(), raw)
        for opts in (dict(limit=0), dict(limit=1), dict(limit=1, joint=True, token_limit=4096)):
            with self.assertRaises(REFUSED):
                reviews.adjudicate(*self.args, engine=self.engine, **opts)
        f.queue._step(f.goal)
        view = f.host.view(f.goal)["development"]
        self.assertNotIn("roundReviews", view)
        self.assertNotIn("insufficientReview", view)
        self.assertEqual(Site(f.data,f.goal).pending_progress(),dict(round=1,step="reviewHeld"))
        self.no_release()

    def test_counterexample_upper_boundary_and_changed_signed_notice(self):
        self.interrupt(basis="依据足够", counterexample="反"*512)
        self.assertEqual(self.account()["status"], "nonconforming")
        local, remote = self.copies
        original = local.read_bytes()
        doc = parse(original)
        doc["signature"] = "0"*128
        remote.write_bytes(encode(doc))
        with self.assertRaises(REFUSED):
            self.account()
        self.assertEqual(remote.read_bytes(), encode(doc))
        self.assertEqual(local.read_bytes(), original)
        self.assertNotIn("reviewUsage", self.case.host.view(self.case.goal)["development"])
        self.no_release()

    def test_v1_even_a_single_segment_never_qualifies(self):
        self.interrupt(segmented=True)
        self.denied()
        self.no_release()

    def test_valid_unsealed_answer_and_other_defects_do_not_qualify(self):
        self.interrupt()
        sample = parse(self.saved)
        bad = [answer(basis="据"*100), answer(basis="据"*513),
               answer(decision="正向"), answer(decision="退回"), answer(decision="未知"),
               answer(counterexample="短   "), answer(counterexample=7), answer(extra=True),
               answer().replace("{", '{"decision":"无法判断",', 1), answer()+"trailing", '{"basis":']
        variants = [dict(raw=raw) for raw in bad]
        variants.extend([dict(request="0"*64), dict(engine="0"*64), dict(elapsedMs=True),
                         dict(elapsedMs=-1), dict(extra=True),
                         dict(counts=dict(prompt=True, completion=80, total=81)),
                         dict(counts=dict(prompt=420, completion=80, total=501)),
                         dict(counts=dict(prompt=420, completion=257, total=677)),
                         dict(counts=dict(prompt=3900, completion=80, total=3980))])
        blobs = [encode(dict(sample, **change)) for change in variants]
        blobs.append(b'{"elapsedMs":90,' + self.saved[1:])
        for index, raw in enumerate(blobs):
            with self.subTest(index=index), altered(self.result, raw):
                # Even a matching external digest does not cure a malformed receipt.
                with self.assertRaises(REFUSED):
                    self.account(sha=checksum(raw))
                self.assertEqual(self.result.read_bytes(), raw)
                self.assertFalse(any(p.exists() for p in self.copies))
        self.no_release()

    def test_original_bytes_current_inputs_and_dual_assignment_required(self):
        self.interrupt()
        self.denied(sha="0"*64)
        self.denied(args=(*self.args[:5], ["已改方法"], *self.args[6:]))
        f = self.case
        for path in (self.claim / "plan.json", self.local / "review-input.json",
                     f.log, self.args[-1], f.tested / "view.css", *self.paths(".assigned")):
            for data in (None, b"{}"):
                with self.subTest(file=path, data=data), altered(path, data):
                    self.denied()
        left, right = self.paths(".assigned")
        doc = parse(left.read_bytes())
        doc["signature"] = "0"*128
        with altered(left, encode(doc)), altered(right, encode(doc)):
            self.denied()
        with altered(self.result, self.saved + b"\n"), self.assertRaises(REFUSED):
            self.account()
        with altered(self.result, None), self.assertRaises(REFUSED):
            self.account()
        with altered(f.reviewer.home / "STOP", b""):
            self.denied()
        self.no_release()

    def test_active_engine_conflicts_and_lost_journal_fence(self):
        self.interrupt()
        lock = os.open(self.engine, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.denied()
        finally:
            os.close(lock)
        for suffix in (".context", ".context-final", ".decision", ".evidence", ".assigned-joint"):
            for path in self.paths(suffix):
                with self.subTest(path=path), altered(path, b"{}"):
                    self.denied()
        with altered(self.claim / "complete", b"null"):
            self.denied()
        self.account()
        # A partial backup with only the new notice must still block dispatch.
        self.claim.rename(self.claim.with_name("missing-journal"))
        for p in (*self.paths(".assigned"), self.local / "review-input.json"):
            p.unlink()
        with self.assertRaises(REFUSED):
            reviews.adjudicate(*self.args, engine=self.engine, limit=1)
        self.assertFalse(self.claim.exists())
        self.no_release()
