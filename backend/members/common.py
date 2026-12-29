"""Persistent identity, scoped responsibility facts, evidence-backed experience and control leases.

This module is a member registry, not a task ledger. Task state and receipts stay in
Stage E/Orca; this database stores stable member identity, assignment references,
provenance links and the minimum facts needed to attribute responsibility.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import uuid
from typing import Any, Iterable

SCHEMA_VERSION = 1
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,160}$")
_REF = re.compile(r"^[A-Za-z0-9_.:/#?=&%+-]{1,512}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MEMBER_PREFIX = "mem_"
_MEMBER_STATES = {"candidate", "active", "dormant", "paused", "retired", "reclaimed"}
_EVENT_TYPES = {
    "accepted", "first_action", "receipt", "attempt", "blocker_opened",
    "blocker_resolved", "handoff", "contribution", "failure", "closed", "review",
}
_SOURCE_SYSTEMS = {"stage-e", "orca", "host", "independent-review"}
_EXPERIENCE_OUTCOMES = {"useful", "failure", "mixed", "unknown"}
_EXPERIENCE_STATES = {"candidate", "confirmed", "rejected", "retracted", "corrected"}


class MemberError(ValueError):
    """Invalid identity, assignment, evidence or lifecycle operation."""


class LeaseConflict(MemberError):
    """A control lease is held by another current runtime or its fence is stale."""


class NotEligible(MemberError):
    """The member has no current, project-scoped assignment for this work."""


def _now() -> float:
    return time.time()


def _identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise MemberError(f"invalid {field}")
    return value


def _reference(value: str, field: str) -> str:
    if (not isinstance(value, str) or not _REF.fullmatch(value)
            or ".." in value.split("/")):
        raise MemberError(f"invalid {field}")
    return value


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise MemberError("value is not JSON-safe") from exc


def _json_read(value: str, default: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _refs(refs: Iterable[dict], *, minimum: int = 1) -> list[dict]:
    rows = []
    for ref in refs or ():
        if not isinstance(ref, dict) or set(ref) != {"kind", "ref", "sha256"}:
            raise MemberError("evidence ref must contain kind, ref and sha256")
        kind = _identifier(ref["kind"], "evidence kind")
        value = _reference(ref["ref"], "evidence ref")
        digest = ref["sha256"]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise MemberError("evidence ref requires a lowercase SHA-256")
        rows.append({"kind": kind, "ref": value, "sha256": digest})
    if len(rows) < minimum:
        raise MemberError("source evidence is required")
    unique = {(r["kind"], r["ref"], r["sha256"]) for r in rows}
    if len(unique) != len(rows):
        raise MemberError("duplicate evidence ref")
    return rows


def _scope(scope: Iterable[str]) -> list[str]:
    result = sorted(set(scope or ()))
    if not result or any(s not in {"read", "execute", "write", "review", "handoff"} for s in result):
        raise MemberError("assignment scope must use supported, non-empty actions")
    return result
