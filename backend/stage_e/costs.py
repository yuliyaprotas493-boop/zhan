"""Budgeted quotes. Only explicitly supplied CNY costs, no purchases or quality claims."""
from itertools import combinations
import json
import re
from unicodedata import category, normalize

from batch2_protocol import Refusal
from .project_sources import safe_path

MAX_QUOTE = 8192
_LIMITS = {"最短月数", "最长月数", "总预算元"}
_QUOTE = {"方案", "一次性元", "每月元", "退出元", "依据"}


def _require(ok):
    if not ok:
        raise ValueError("请核对预算和每份报价的字段、金额与月份范围。")


def _object(items):
    data = dict(items)
    _require(len(items) == len(data))
    return data


def _terms(value):
    _require(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?", value))
    yuan, _, part = value.partition(".")
    return int(yuan) * 100 + int(part.ljust(2, "0"))


def _label(value, limit):
    _require(isinstance(value, str) and 1 <= len(value) <= limit and value == value.strip()
             and not any(category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value))
    return value


def parse(files):
    """Bind normalized but not rounded quote inputs to the original file inventory."""
    _require(type(files) is dict and 3 <= len(files) <= 33 and "预算.json" in files)
    offers, names, basis = [], set(), {}
    for name, raw in files.items():
        _require(isinstance(name, str) and "/" not in name and name.endswith(".json")
                 and isinstance(raw, bytes) and len(raw) <= MAX_QUOTE)
        try:
            safe_path(name)
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
        except (ValueError, RecursionError, Refusal):
            raise ValueError("只接受顶层、无重复字段的 UTF-8 预算和报价 JSON。") from None
        _require(type(data) is dict)
        if name == "预算.json":
            _require(data.keys() == _LIMITS)
            lo, hi = data["最短月数"], data["最长月数"]
            _require(type(lo) is type(hi) is int and 1 <= lo <= hi <= 120)
            basis = dict(minMonths=lo, maxMonths=hi, budgetFen=_terms(data["总预算元"]))
        else:
            _require(data.keys() == _QUOTE)
            label = _label(data["方案"], 48)
            identifier = " ".join(normalize("NFKC", label).casefold().split())
            _require(identifier and identifier not in names)
            names.add(identifier)
            offers.append(dict(name=label, source=_label(data["依据"], 120),
                               upfrontFen=_terms(data["一次性元"]), monthlyFen=_terms(data["每月元"]),
                               exitFen=_terms(data["退出元"])))
    return dict(**basis, options=sorted(offers, key=lambda r: r["name"]))


def evaluate(basis):
    """Compare integer linear totals at the only months where the order can change."""
    lo, hi, limit = basis["minMonths"], basis["maxMonths"], basis["budgetFen"]
    cuts = {lo, hi + 1}
    lines, options = [], []
    for quote in basis["options"]:
        fixed = quote["upfrontFen"] + quote["exitFen"]
        rate = quote["monthlyFen"]
        first, last = fixed + lo * rate, fixed + hi * rate
        through = None
        if first <= limit:
            through = hi if not rate else min(hi, (limit - fixed) // rate)
            cuts.add(through + 1)
        options.append(dict(quote, firstFen=first, lastFen=last, withinThrough=through))
        lines.append((fixed, rate, quote["name"]))
    for (a, m, _), (b, n, _) in combinations(lines, 2):
        if m != n:
            # Include an integral crossing itself so a one-month tie survives.
            month = (b - a) // (m - n)
            if lo <= month <= hi:
                cuts.update((month, month + 1))
    boundaries = sorted(cuts)
    bands = []
    for start, end in zip(boundaries, boundaries[1:]):
        costs = [(fee + start * month, name) for fee, month, name in lines]
        lowest = min(cost for cost, _ in costs)
        best = [name for cost, name in costs if cost == lowest and cost <= limit]
        if bands and bands[-1]["best"] == best:
            bands[-1]["through"] = end - 1
        else:
            bands.append({"from": start, "through": end - 1, "best": best})
    return dict(basis, schema="zhan.cost-comparison.v1", currency="CNY", options=options, bands=bands)


def render(basis):
    return json.dumps(evaluate(basis), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
