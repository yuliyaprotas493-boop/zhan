"""Optional consistency check for the isolated shared + local proxy topology.

Run under exclusive host ownership, after all callers, log imports and stops.
Never edits a ledger or grants approval. Legacy/unlinked receipts need review.
"""
from .wakeup_proxy import DrainError, WakeBudgetProxy


def _closed(proxy):
    if not isinstance(proxy, WakeBudgetProxy) or proxy.final_snapshot is None:
        raise DrainError("missing final snapshot")
    proxy.stop()  # sticky processing failures cannot be bypassed with a clean-looking snapshot
    rows = proxy.ledger.entries()
    snap = proxy.ledger.snapshot()
    if (proxy.final_snapshot != snap or proxy.thread.is_alive() or proxy.server.fileno() != -1
            or snap["activeLeases"] or snap["activeReserved"] or snap["pendingTokens"]
            or snap["pendingCalls"] or snap["conflicts"] or snap["unknownUsage"]
            or (snap["requireCost"] and snap["costUnknownCalls"])):
        raise DrainError("unstable or unresolved ledger")
    if (snap["spent"] != snap["verifiedTokens"] or snap["spent"] > snap["maxTotalTokens"]
            or len(rows) != snap["calls"] or len(rows) != snap["settled"]
            or (snap["maxSteps"] is not None and len(rows) > snap["maxSteps"])
            or any(r["status"] != "settled" or not r["receipt"] or r["pending"] for r in rows.values())
            or sum(r["charged"] for r in rows.values()) != snap["spent"]):
        raise DrainError("unlinked charge, legacy balance or exceeded limit")
    return rows, snap


def check_close(shared, summary, workers=()):
    """Check one org's current summary and every local ledger. Raises on uncertainty."""
    entries, snap = _closed(shared)
    expected = {"stepsUsed": len(entries), "ledgerSpentTokens": snap["spent"],
                "ledgerPromptTokens": snap["prompt"], "ledgerCompletionTokens": snap["completion"],
                "pendingTokens": 0, "ledgerUnknownUsageCalls": 0, "receiptConflicts": 0,
                "verifiedTokens": snap["verifiedTokens"], "maxSteps": snap["maxSteps"],
                "maxTotalTokens": snap["maxTotalTokens"],
                "remainingTokens": snap["maxTotalTokens"] - snap["spent"],
                "remainingSteps": snap["maxSteps"] - len(entries)}
    if any(summary.get(k) != v for k, v in expected.items()):
        raise DrainError("budget summary does not match closed ledger")
    seen, local = set(), {}
    for worker in workers:
        rows, _ = _closed(worker)
        if local.keys() & rows.keys():
            raise DrainError("duplicate invocation across workers")
        local.update(rows)
    for call in summary["calls"]:
        if not call["forwarded"]:
            continue
        key = call["invocation"]
        row = entries.get(key)
        if (key in seen or not row or call.get("receiptId") != row["receipt"]
                or call.get("leaseId") != row["lease_id"] or call.get("chargedTokens") != row["charged"]
                or call.get("totalTokens") != row["charged"]):
            raise DrainError("missing or inconsistent shared receipt")
        seen.add(key)
        if call["role"] == "worker":
            linked = local.pop(key, None)
            if not linked or any(linked[k] != row[k] for k in ("receipt", "charged", "prompt", "completion", "cost")):
                raise DrainError("missing or inconsistent worker receipt")
    if seen != entries.keys() or local:
        raise DrainError("unattributed call")
