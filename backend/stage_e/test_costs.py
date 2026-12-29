"""The optimized crossover calculation must preserve every including/excluding boundary."""
from copy import deepcopy
import json
import random
import unittest

from .costs import evaluate, parse, render


def sheet(rows, *, low=1, high=120, limit=100):
    return dict(minMonths=low, maxMonths=high, budgetFen=limit,
                options=[dict(name=str(i), source="演练", upfrontFen=fixed, monthlyFen=fee, exitFen=exit_fee)
                         for i, (fixed, fee, exit_fee) in enumerate(rows)])


class CostBands(unittest.TestCase):
    def test_exact_intersection_and_exit_fee(self):
        result = evaluate(sheet([(0, 5, 1), (24, 1, 1), (24, 1, 1)], low=3, high=12, limit=32))
        self.assertEqual(result["bands"], [
            {"from": 3, "through": 5, "best": ["0"]},
            {"from": 6, "through": 6, "best": ["0", "1", "2"]},
            {"from": 7, "through": 7, "best": ["1", "2"]},
            {"from": 8, "through": 12, "best": []}])
        self.assertEqual([o["withinThrough"] for o in result["options"]], [6, 7, 7])

    def test_zero_and_trailing_fen(self):
        budget = dict(最短月数=120, 最长月数=120, 总预算元="0")
        offer = dict(方案="基础", 一次性元="0", 每月元="0", 退出元="0", 依据="演练甲")
        premium = dict(offer, 方案="另购", 一次性元="999999999.99", 每月元="0.01", 退出元="1.1")
        raw = {k+".json": json.dumps(v).encode() for k, v in {"预算": budget, "1": offer, "2": premium}.items()}
        report = json.loads(render(parse(raw)))
        self.assertEqual(report["bands"], [{"from": 120, "through": 120, "best": ["基础"]}])
        actual = {o["name"]: o for o in report["options"]}
        self.assertEqual(actual["另购"]["lastFen"], 100_000_000_229)
        self.assertIsNone(actual["另购"]["withinThrough"])
        self.assertEqual(actual["基础"]["withinThrough"], 120)
        self.assertEqual(render(parse(raw)), render(parse(dict(reversed(list(raw.items()))))))

    def test_pairwise_envelope_matches_all_months(self):
        rng = random.Random(1717)
        for _ in range(500):
            low = rng.randint(1, 120)
            high = rng.randint(low, 120)
            limit = rng.randint(0, 4000)
            lines = [(rng.randint(0, 1000), rng.randint(0, 40), rng.randint(0, 5))
                     for _ in range(rng.randint(2, 32))]
            raw = sheet(lines, low=low, high=high, limit=limit)
            before = deepcopy(raw)
            result = evaluate(raw)
            self.assertEqual(before, raw)
            flattened, affordable = {}, [None]*len(lines)
            for band in result["bands"]:
                self.assertLessEqual(band["from"], band["through"])
                for month in range(band["from"], band["through"]+1):
                    self.assertNotIn(month, flattened)
                    flattened[month] = band["best"]
            self.assertEqual(list(flattened), list(range(low, high+1)))
            for month, actual in flattened.items():
                totals = [f + r*month + x for f, r, x in lines]
                minimum = min(totals)
                expected = []
                for number, cost in enumerate(totals):
                    if cost <= limit:
                        affordable[number] = month
                        if cost == minimum:
                            expected.append(str(number))
                self.assertEqual(actual, expected)
            self.assertEqual(affordable, [o["withinThrough"] for o in result["options"]])
