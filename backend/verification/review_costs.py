"""Independent read-only price check. No execution, workspace or signing dependencies."""
from decimal import Decimal
import json
import re
from unicodedata import category, normalize


def _require(valid):
    if not valid:
        raise ValueError("预算或方案原件不符合约定")


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _load(raw, fields):
    _require(type(raw) is bytes and len(raw) <= 8192)
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("报价资料格式错误") from None
    _require(type(value) is dict and set(value) == fields)
    return value


def _fen(text):
    _require(type(text) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?", text))
    # Exact integer ratio avoids rounding even if another component changed decimal precision.
    n, d = Decimal(text).as_integer_ratio()
    return n * 100 // d


def _label(value, limit):
    _require(type(value) is str and 1 <= len(value) <= limit and value == value.strip()
             and all(category(c) not in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value))
    return value


def rebuild(files: dict[str, bytes]) -> tuple[dict, bytes]:
    """Validate pinned originals and compare every month, returning the basis and report bytes."""
    _require(type(files) is dict and 3 <= len(files) <= 33 and "预算.json" in files)
    budget = _load(files["预算.json"], {"最短月数", "最长月数", "总预算元"})
    first, last = budget["最短月数"], budget["最长月数"]
    _require(type(first) is int and type(last) is int and 1 <= first <= last <= 120)
    cap = _fen(budget["总预算元"])
    names, options = set(), []
    for path, raw in files.items():
        if path == "预算.json":
            continue
        _require(type(path) is str and path.endswith(".json") and not path.startswith(".")
                 and len(path) <= 240 and "/" not in path and "\\" not in path and "__GOALID__" not in path
                 and all(category(c) not in {"Cc", "Cs", "Zl", "Zp"} for c in path))
        row = _load(raw, {"方案", "一次性元", "每月元", "退出元", "依据"})
        name = _label(row["方案"], 48)
        key = " ".join(normalize("NFKC", name).casefold().split())
        _require(key and key not in names)
        names.add(key)
        options.append(dict(name=name, source=_label(row["依据"], 120), upfrontFen=_fen(row["一次性元"]),
                            monthlyFen=_fen(row["每月元"]), exitFen=_fen(row["退出元"])))
    options.sort(key=lambda o: o["name"])
    basis = dict(minMonths=first, maxMonths=last, budgetFen=cap, options=options)
    bands = []
    totals = [dict(o, withinThrough=None) for o in options]
    for month in range(first, last + 1):
        best, lowest = [], cap
        for option in totals:
            cost = option["upfrontFen"] + month * option["monthlyFen"] + option["exitFen"]
            if month == first:
                option["firstFen"] = cost
            if month == last:
                option["lastFen"] = cost
            if cost <= cap:
                option["withinThrough"] = month
            if cost < lowest:
                lowest, best = cost, []
            if cost == lowest:
                best.append(option["name"])
        if bands and bands[-1]["best"] == best:
            bands[-1]["through"] = month
        else:
            bands.append({"from": month, "through": month, "best": best})
    report = dict(basis, schema="zhan.cost-comparison.v1", currency="CNY", bands=bands, options=totals)
    rendered = json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    return basis, rendered.encode("utf-8")
