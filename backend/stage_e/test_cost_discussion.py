"""Pure journal rules and Linux read-lock tests. No authorization, signature or task created."""
import fcntl
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
import unittest

from . import decision_costs as dc
from .deliberations import _apply, _advice, _command
from .costs import render

SAMPLE = Path(__file__).resolve().parents[2]/"docs/batch3/round17/evidence"


class QuoteDiscussion(unittest.TestCase):
    def setUp(self):
        self.meta = json.loads((SAMPLE/"goal.json").read_bytes())
        self.data = (SAMPLE/"browser/COSTS.json").read_bytes()

    def start(self, months=6):
        source = dc._project(self.meta["goalId"], self.meta["capsule"]["integrity"], self.meta["text"], months, self.data)
        view = dict(revision=0, status="open", outcomes=[], history=[], actionAllowed=False)
        _apply(view, dict(kind="fromCosts", costSnapshot=source), 1)
        return view

    def test_no_provenance_or_amounts_from_regular_requests(self):
        view = self.start()
        with self.assertRaises(ValueError):
            _command(dict(requestId="r", kind="fromCosts", expectedRevision=1, costSnapshot=view["costSnapshot"]),
                     create=False)
        with self.assertRaises(ValueError):
            _command(dict(requestId="r", text="对比", costSnapshot=view["costSnapshot"]), create=True)

    def test_compares_all_including_non_winning_and_unpriced(self):
        view = self.start(3)
        self.assertEqual(view["options"], ["租用", "购入", "定制"])
        self.assertFalse(view["actionAllowed"])
        self.assertIsNone(view["selected"])
        self.assertIn("1,200 元", _advice(view)["suggestion"])
        _apply(view, dict(kind="choose", option="定制"), 2)
        self.assertIn("超出预算 480 元", _advice(view)["suggestion"])
        _apply(view, dict(kind="option", option="借用"), 3)
        _apply(view, dict(kind="choose", option="借用"), 4)
        self.assertIn("没有对应的已核算报价", _advice(view)["suggestion"])

    def test_term_and_refutation_change_advice_without_mutating_history(self):
        view = self.start()
        self.assertIn("并列最低", _advice(view)["suggestion"])
        _apply(view, dict(kind="choose", option="租用", reason="更灵活"), 2, advice_at_choice=_advice(view))
        _apply(view, dict(kind="outcome", impact="refuted", text="无法按月退出"), 3)
        self.assertTrue(view["needsReview"])
        self.assertIn("解约条款", _advice(view)["question"])
        self.assertFalse(view["outcomes"][0]["verified"])
        _apply(view, dict(kind="remember", outcomeRevision=3, trigger="按月退出"), 4)
        _apply(view, dict(kind="choose", option="购入"), 5)
        self.assertNotIn("解约条款", _advice(view)["question"])
        self.assertIn("并列最低", view["history"][1]["adviceAtChoice"]["suggestion"])
        self.assertFalse(view["needsReview"])
        self.assertEqual(view["history"][1]["reason"], "更灵活")

    def test_revision_or_withdrawal_keeps_only_historical_source(self):
        for change in [dict(kind="revise", text="先考察售后"), dict(kind="withdraw")]:
            view = self.start()
            _apply(view, change, 2)
            self.assertNotIn("costSnapshot", view)
            self.assertIn("costSnapshot", view["history"][0])
            self.assertTrue(not view["options"] and not view["selected"])

    def test_32_offers_can_be_discussed_even_if_none_fits(self):
        self.data = render(dict(minMonths=1, maxMonths=10, budgetFen=1, options=[
            dict(name=f"报价{i:02d}", source="演练", upfrontFen=2, monthlyFen=0, exitFen=0)
            for i in range(32)])).encode()
        view = self.start()
        self.assertEqual(len(_advice(view)["candidates"]), 32)
        self.assertIn("都超预算", _advice(view)["suggestion"])
        self.assertEqual(view["costSnapshot"]["best"], [])
        self.assertIsNone(view["selected"])

    def test_eligibility_changes_exclude_the_old_minimum(self):
        view = self.start(12)
        _apply(view, dict(kind="removeOption", option="购入"), 2)
        self.assertIn("都超预算", _advice(view)["suggestion"])
        self.assertEqual(view["costSnapshot"]["best"], ["购入"])

    def test_only_the_read_lock_waits_and_expires(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"goal.lock"
            with path.open("wb") as writer, path.open("rb") as reader:
                fcntl.flock(writer, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    dc._shared(reader, timeout=.01)
                release = Timer(.02, fcntl.flock, (writer, fcntl.LOCK_UN))
                release.start()
                dc._shared(reader)
                release.join()
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
