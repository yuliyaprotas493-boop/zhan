"""Opt-in in-process assembly for the frozen v1 contract. No HTTP dispatch."""
from __future__ import annotations

import importlib
import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from types import MappingProxyType

SPEC = json.loads((Path(__file__).resolve().parents[2] / "docs/batch2/ports.json").read_text("utf-8"))
VERSION = SPEC["v"]
PORTS = SPEC["ports"]
SCOPE = ("org_id", "project_id", "goal_id", "revision")
LEVELS = ("unit_id", "attempt_id", "invocation_id")
STATUSES = {"ok", "waiting", "denied", "conflict", "unknown", "error"}
STATES = {
    "dispatch": {"succeeded", "failed", "unknown"}, "reserve": {"reserved"},
    "mark_sending": {"sending"}, "settle": {"settled", "held"}, "hold": {"held"},
    "release": {"released"}, "lookup": {"reserved", "sending", "held", "settled", "released", "absent"},
}


def natural(v):
    return type(v) is int and v >= 0


def text(v):
    return isinstance(v, str) and bool(v.strip())


def resources(rows):
    seen = set()
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"pool_id", "unit", "amount"}:
            return False
        pair = row["pool_id"], row["unit"]
        if not all(map(text, pair)) or pair in seen:
            return False
        if not re.fullmatch(r"tokens|steps|slots|bytes|ms|money:[A-Z]{3}:[0-9]+", pair[1]):
            return False
        if row["amount"] is not None and not natural(row["amount"]):
            return False
        seen.add(pair)
    return True


def fields(data, names, op):
    if not isinstance(data, dict) or not set(names) <= data.keys():
        return False
    for name in names:
        value = data[name]
        if value is None:
            if name in {"review_ref", "acceptance_ref", "usage"}:
                continue
            if name == "receipt_ref" and data.get("state") == "unknown":
                continue
            if name == "reservation_id" and data.get("state") == "absent":
                continue
            return False
        if name in {"epoch", "expected_epoch", "max_chars", "chars", "policy_version"}:
            valid = natural(value)
        elif name in {"controlled", "matched", "valid", "current", "deliverable"}:
            valid = type(value) is bool
        elif name in {"resources", "usage"}:
            valid = resources(value)
        elif name in {"request_hash", "artifact_digest"}:
            valid = text(value) and re.fullmatch("[0-9a-f]{64}", value)
        elif name.endswith("_refs") or name == "reasons":
            valid = isinstance(value, list) and all(map(text, value))
        elif name == "participants":
            required = {"member_id", "runtime_id", "model_family", "evidence_ref"}
            valid = isinstance(value, list) and all(
                isinstance(p, dict) and required <= p.keys() and
                all(p[k] is None or text(p[k]) for k in required) for p in value)
        elif name == "state":
            valid = text(value) and value in STATES[op]
        elif name == "expires_at":
            valid = text(value) and value.endswith(("Z", "+00:00")) and "T" in value
            if valid:
                try:
                    datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    return False
        else:
            valid = text(value)
        if not valid:
            return False
    return True


def accepts(role, m):
    if not isinstance(m, dict) or set(m) != {"v", "op", "key", "data"} or m["v"] != VERSION:
        return False
    op, k = m["op"], m["key"]
    rules = PORTS[role]["operations"]
    if not text(op) or op not in rules or not isinstance(k, dict) or set(k) != set(SCOPE + LEVELS):
        return False
    if not all(text(k[x]) for x in SCOPE[:3]) or not natural(k["revision"]) or k["revision"] < 1:
        return False
    depth = sum(k[x] is not None for x in LEVELS)
    if not all(text(k[x]) for x in LEVELS[:depth]):
        return False
    if depth < (3 if role in "AB" else 0 if op in {"history", "evaluate"} else 1):
        return False
    return fields(m["data"], rules[op]["required"], op)


def response_valid(role, request, result):
    if not isinstance(result, dict) or not isinstance(result.get("data"), dict):
        return False
    if any(result.get(x) != request[x] for x in ("v", "key", "op")) or not accepts(role, {
            **request, "key": result["key"]}):
        return False
    status, code = result.get("status"), result.get("code")
    if not text(status) or status not in STATUSES or not text(code) or not re.fullmatch("[A-Z][A-Z0-9_]*", code):
        return False
    if status != "ok":
        return code != "OK"
    op, d = request["op"], result["data"]
    if code != "OK" or not fields(d, PORTS[role]["operations"][op]["on_ok"], op):
        return False
    if op == "evaluate":
        if d["machine"] not in ("pass", "fail", "pending") or d["review"] not in (
                "pass", "fail", "pending", "not_required") or d["acceptance"] not in (
                "pending", "accepted", "rejected"):
            return False
        if d["deliverable"] and (d["machine"] != "pass" or d["review"] not in ("pass", "not_required")):
            return False
        if d["acceptance"] == "accepted" and not request["data"]["acceptance_ref"]:
            return False
    if op == "verify" and d["matched"] and d["artifact_digest"] != request["data"]["artifact_digest"]:
        return False
    if op == "compile" and d["chars"] > request["data"]["max_chars"]:
        return False
    return True


class CheckedPort:
    def __init__(self, role, target, authorize):
        self.role, self.target, self.authorize = role, target, authorize

    def handle(self, message):
        m = deepcopy(message) if isinstance(message, dict) else {}
        envelope = {"v": VERSION, "op": m.get("op"), "key": m.get("key"), "data": {}}

        def stop(code, status="denied"):
            return dict(envelope, status=status, code=code)

        if not accepts(self.role, m):
            return stop("INVALID_CONTRACT")
        if self.target is None:
            return stop("NOT_CONFIGURED")
        try:
            if self.authorize(self.role, deepcopy(m)) is not True:
                return stop("NOT_AUTHORIZED")
        except Exception:
            return stop("AUTHORITY_UNAVAILABLE")
        try:
            out = self.target.handle(deepcopy(m))
            if response_valid(self.role, m, out):
                return deepcopy(out)
        except Exception:
            # A lost response may follow an irreversible effect. Never retry here.
            pass
        return stop("OUTCOME_UNKNOWN", "unknown")


class Assembly:
    """Installed by the trusted host only. Never load module names from a request."""

    def __init__(self, root, *, authorize, resolve, store, factories=None, extra=None):
        self._ports = {}
        self._state = {}
        for role in "BCDEFA":
            deps = dict((extra or {}).get(role, {}))
            deps.update(resolve=resolve, store=store)
            if role == "A":
                deps["ports"] = MappingProxyType(dict(self._ports))
                if any(s != "constructed" for s in self._state.values()):
                    self._state[role] = "dependencies_missing"
                    self._ports[role] = CheckedPort(role, None, authorize)
                    continue
            target = None
            try:
                factory = (getattr(importlib.import_module(PORTS[role]["module"]), "build_port", None)
                           if factories is None else factories.get(role))
                if not callable(factory):
                    self._state[role] = "factory_missing"
                else:
                    candidate = factory(root=Path(root), deps=deps)
                    if not callable(getattr(candidate, "handle", None)):
                        raise TypeError("invalid port")
                    target = candidate
                    self._state[role] = "constructed"
            except ModuleNotFoundError as exc:
                name = PORTS[role]["module"]
                self._state[role] = "missing" if exc.name in (name, name.split(".")[0]) else "import_error"
            except Exception:
                self._state[role] = "construction_error"
            self._ports[role] = CheckedPort(role, target, authorize)
        self.ports = MappingProxyType(self._ports)

    def snapshot(self):
        return {"version": VERSION, "ports": self._state.copy(), "liveDispatch": False}


def preflight():
    """Construct only; no real workspace, material access, or authority survives."""
    from tempfile import TemporaryDirectory

    def unavailable(*args):
        raise RuntimeError("material access disabled during preflight")

    with TemporaryDirectory() as root:
        return Assembly(root, authorize=lambda *_: False, resolve=unavailable, store=unavailable).snapshot()
