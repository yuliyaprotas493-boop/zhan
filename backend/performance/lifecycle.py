"""Single-owner loopback proxies for the integrated ledger. No alternate ledger."""
from concurrent.futures import ThreadPoolExecutor
import threading

from .wakeup_proxy import DrainError, WakeBudgetProxy


class LifecycleProxy(WakeBudgetProxy):
    """Preserve dispatch fences, payload fingerprints and all integrated policy."""
    def __init__(self, *args, **kwargs):
        try:
            super().__init__(*args, **kwargs)
        except BaseException:
            # Base construction can fail between ledger creation and binding.
            if hasattr(self, "ledger"):
                self.ledger.close()
            raise


def require_clear(proxy, summary=None):
    """Called after drain, under exclusive ownership. Never resolve a hold here."""
    proxy.stop()
    snap = proxy.final_snapshot
    if (not snap or proxy.thread.is_alive() or proxy.server.fileno() != -1 or proxy._clients
            or proxy.ledger._conns or snap != proxy.ledger.snapshot()
            or any(snap[k] for k in ("activeLeases", "activeReserved", "pendingCalls",
                                     "pendingTokens", "unknownUsage", "conflicts"))
            or (snap["requireCost"] and snap["costUnknownCalls"])
            or (snap["costCapUsd"] is not None and snap["knownCostUsd"] is not None
                and snap["knownCostUsd"] > snap["costCapUsd"])
            or snap["spent"] > snap["maxTotalTokens"]
            or (snap["maxSteps"] is not None and snap["calls"] > snap["maxSteps"])):
        raise DrainError("unresolved proxy or ledger")
    if summary is not None:
        expected = dict(stepsUsed=snap["calls"], ledgerSpentTokens=snap["spent"],
                        verifiedTokens=snap["verifiedTokens"], pendingTokens=0,
                        ledgerUnknownUsageCalls=0, receiptConflicts=0,
                        costUnknownCalls=snap["costUnknownCalls"], knownCostUsd=snap["knownCostUsd"])
        if any(summary.get(k) != v for k, v in expected.items()):
            raise DrainError("budget changed during drain")
        rows = proxy.ledger.entries()
        seen = set()
        for c in summary["calls"]:
            if not c.get("forwarded"):
                continue
            key = c.get("invocation")
            r = rows.get(key)
            if (not key or key in seen or not r or not r["receipt"] or not r["payload_hash"]
                    or r["dispatch_state"] != "settled" or r["pending"] or r["conflict"]
                    or c.get("leaseId") != r["lease_id"] or c.get("receiptId") != r["receipt"]
                    or c.get("totalTokens") != r["charged"] or c.get("chargedTokens") != r["charged"]
                    or c.get("cost_usd") != r["cost"]):
                raise DrainError("unlinked shared receipt")
            seen.add(key)
        if len(seen) != snap["calls"] or snap["spent"] != snap["verifiedTokens"]:
            raise DrainError("incomplete shared evidence")


class BoundedProxy(LifecycleProxy):
    """Optional request-thread reuse WITHIN one authority and one ledger only.

    No queue or cross-proxy worker sharing. Refuse excess connections before
    reading the request or reserving. Clients must not infer retry permission.
    """
    def __init__(self, *args, slots=8, **kwargs):
        if type(slots) is not int or not 1 <= slots <= 64:
            raise ValueError("invalid local slots")
        super().__init__(*args, **kwargs)
        try:
            self._available = threading.BoundedSemaphore(slots)
            self._pool = ThreadPoolExecutor(slots, thread_name_prefix="budget-handler")
            # LIFO: stop already joined listener, join handlers before server/DB close.
            self._resources.callback(self._pool.shutdown, wait=True)
            self.server.process_request = self._submit
            self.rejected = 0
        except BaseException:
            self._resources.close()
            raise

    def _submit(self, sock, address):
        if not self._available.acquire(blocking=False):
            self.rejected += 1
            self.server.shutdown_request(sock)
            return
        try:
            self._pool.submit(self._handle_one, sock, address)
        except BaseException:
            self._fault.set()
            self._available.release()
            raise

    def _handle_one(self, sock, address):
        try:
            self.server.process_request_thread(sock, address)
        except BaseException:
            self._fault.set()
            raise
        finally:
            self._available.release()
