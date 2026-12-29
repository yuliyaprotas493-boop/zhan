"""An execution result alone must never read as an approval or delivery."""
from copy import deepcopy
import json
from unittest import TestCase

from . import test_fixed_roster
from .project_intent import COSTS, DUPLICATES, HANDOVER, OBJECTIVE
from .project_acceptance import _order_progress


class OrderProgress(TestCase):
    def setUp(self):
        self.fixtures = f = test_fixed_roster.FixedRoster()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def check(self, host, objective, expected, size):
        before = host.submit_text(objective, request_id="local-progress")
        if before["status"] == "running":
            self.assertEqual(before["verdictLabel"], "正在办理，尚未交付")
            work = before["projectDelivery"]["work"]
            self.assertEqual(work["checked"], 0)
            self.assertEqual(work["responsibility"]["checkers"], [])
            self.assertEqual(work["responsibility"]["next"], "check")
            before = host.advance(before["id"])
        self.assertEqual(before["status"], "awaiting_review")
        self.assertFalse(before["task_passed"])
        self.assertEqual(before["costLabel"], "本机执行，零费用")
        self.assertFalse(before["projectDelivery"]["verified"])
        state = before["projectDelivery"]["work"]
        chain = state["responsibility"]
        self.assertEqual({k: v for k, v in state.items() if k != "responsibility"},
                         dict(kind=expected, inputCount=size, checked=size, pendingInputs=size,
                              pendingSummary=False, summaryReady=False, unsettled=False))
        self.assertEqual(chain["next"], "reviewInputs")
        self.assertEqual(sum(row["checked"] for row in chain["checkers"]), size)
        self.assertFalse(chain["summary"]["done"])
        self.assertEqual(chain["review"], dict(keyConfigured=False, approvedInputs=0, approvedSummary=False))
        self.assertNotIn("private", json.dumps(state))
        self.assertEqual(sum(p["receipts"] for p in before["projectDelivery"]["participants"]), size)
        meta = host.workbench.meta(before["id"])
        self.assertEqual(host.view(before["id"])["projectDelivery"]["work"], state)
        self.assertEqual(meta, host.workbench.meta(before["id"]))
        self.assertFalse(meta["modelCalls"])
        return meta, before

    def test_orders_are_taken_from_the_grant(self):
        for order, kind in ((OBJECTIVE,"inventory"), (DUPLICATES,"duplicates"), (HANDOVER,"handover")):
            with self.subTest(kind=kind):
                host = self.fixtures.open(kind, 2, duplicates=True, handover_check=order == HANDOVER)
                self.check(host, order, kind, 4)

    def test_cost_materials_are_not_a_cost_summary(self):
        base = self.fixtures.base / "quotes"
        base.mkdir()
        data = dict(方案="甲", 一次性元="0", 每月元="22.31", 退出元="2", 依据="来源甲")
        for name, row in (("预算",dict(最短月数=1,最长月数=4,总预算元="100")), ("一",data), ("二",dict(data,方案="乙"))):
            (base/(name+".json")).write_text(json.dumps(row), encoding="utf-8")
        self.fixtures.objective = COSTS
        self.check(self.fixtures.open("quotes", 1, compare_costs=True), COSTS,"costs",3)

    def test_mismatch_and_missing_facts_do_not_gain_credit(self):
        host = self.fixtures.open("local", 1, duplicates=True)
        meta, view = self.check(host, DUPLICATES,"duplicates",4)
        altered = deepcopy(meta)
        altered["receipts"]["file-1"]["status"] = "failed"
        self.assertEqual(_order_progress(host, altered, view)["checked"],3)
        altered = deepcopy(meta)
        altered["delegation"]["settlementPending"] = True
        self.assertTrue(_order_progress(host, altered, view)["unsettled"])
        altered = deepcopy(meta)
        altered["proposal"]["units"][-1]["run"]["input"]["plan_ref"] = "missing"
        self.assertIsNone(_order_progress(host, altered, view))
        altered = deepcopy(meta)
        altered["delegation"]["pending"]["file-1"] = "someone-else"
        self.assertIsNone(_order_progress(host, altered, view))
        changed = deepcopy(view)
        changed["kernel"]["units"][0]["capability"] = "other"
        self.assertIsNone(_order_progress(host, meta, changed))
