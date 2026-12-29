"""Advance signed local work independently of the browser. No signer or owner action here."""
import logging
from hashlib import sha256
import threading
from contextlib import contextmanager, nullcontext

from . import handoff
from .orchestrator import read_json, write_json
from .org_bridge import restore_lease, unresolved
from .request_identity import Busy, command


class AutoFlow:
    def __init__(self, host, publish):
        self.host = host
        self.publish = publish
        self.seen = {}
        self.reuse_seen = {}
        self.attention = set()
        self.rechecked = set()

    def _ready(self, meta):
        data = meta["delegation"]
        if not data["pending"] or unresolved(data):
            return False
        pending = set(data["pending"].values())
        for rec in data["history"]:
            if rec["invocation_id"] not in pending:
                continue
            # The normal D port authenticates the current history, candidate and
            # raw receipt. A filename or a previous wave's signature proves nothing.
            receipt = meta["receipts"][rec["unit_id"]]
            if not self.host.review(restore_lease(rec), rec["artifact_digest"],
                                    tuple(receipt["artifacts"]), bundle=rec["bundle"], evidence={}):
                return False
            pending.remove(rec["invocation_id"])
        return not pending

    def _step(self, gid, signatures):
        wb = self.host.workbench
        with command(wb, gid):
            self.host._check_goal(gid)
            meta = wb.meta(gid)
            if meta["paused"]:
                return
            trial = getattr(wb, "trial", None)
            if trial and not trial.intact():
                raise ValueError("trial files changed")
            background = getattr(wb, "background_order", None)
            if meta["status"] == "running" and background and background.matches(meta):
                wb.advance(gid)
                self.publish({"goalId": gid})
                meta = wb.meta(gid)
            if meta["status"] == "awaiting_review":
                if not signatures or not self._ready(meta):
                    return
                wb.advance(gid)
                self.publish({"goalId": gid})
                meta = wb.meta(gid)
            if meta["status"] != "completed":
                return
            capsule = (meta.get("capsule") or {}).get("integrity")
            path = wb.gdir(gid) / "verification-report.json"
            prior = read_json(path, {}) or {}
            # A worker can stop in between sealing the execution record and
            # opening its independent receipt store. A container PASS alone
            # is not a verified delivery. Re-read only this immutable capsule,
            # once per launch. No new execution, signature or owner decision.
            transient = (prior.get("verdict") == "PASS" and prior.get("task_passed") is False
                    and prior.get("integrity_passed") is False
                    and (prior.get("taskVerdict") or {}).get("reasons")==["project_evidence_unavailable"]
                    and (gid,capsule) not in self.rechecked)
            changed = trial and (
                (prior.get("verdict") == "FAIL" and prior.get("failing") == ["authorization_boundary"])
                or (prior.get("verdict") == "PASS" and not trial.matches(prior)))
            if (capsule and prior.get("verifiedCapsule") == capsule and prior.get("automaticDeliveryCheck") is True
                    and prior.get("ownerRequested") is not True and (transient or changed)
                    and (not trial or trial.intact(full=True))):
                # Recheck the same receipts on a clean restart or package upgrade.
                # Archive the prior verdict first. Never retry a dispatch or approval.
                from batch2_protocol import digest
                write_json(path.with_name("verification-prior-" + digest(prior) + ".json"), prior)
                self.rechecked.add((gid,capsule))
                prior = {}
            if not capsule or (prior.get("verifiedCapsule") == capsule and (
                    prior.get("verdict") in ("FAIL", "INCOMPLETE") or
                    (prior.get("verdict") == "PASS" and
                     (prior.get("automaticDeliveryCheck") is True or prior.get("ownerRequested") is True)))):
                return
            self.host._check_goal(gid)
            handoff.independent_verify(wb, gid, automatic=True)
            self.host._check_goal(gid)
            self.publish({"goalId": gid})

    def _signatures(self):
        folder = self.host.root / "review-requests"
        entries = sorted((p.name, p.lstat().st_ctime_ns) for p in folder.glob("*.sig"))
        return sha256(repr(entries).encode()).digest() if entries else None

    def awaiting_signatures(self, goals):
        """Suspend only after processing this exact snapshot, never during an advance."""
        if not goals:
            return True
        signatures=self._signatures()
        for gid in goals:
            meta=self.host.workbench.gdir(gid)/"meta.json"
            if (gid in self.attention or self.seen.get(gid)!=(meta.stat().st_mtime_ns,signatures)
                    or read_json(meta)["status"]!="awaiting_review"):
                return False
        return True

    def tick(self):
        continuation=getattr(getattr(self.host,"changes",None),"continuation",None)
        if continuation is not None and not continuation.ready():
            return
        if hasattr(self.host,"changes"):
            self.host.changes.queue.scan()
            if hasattr(self.host.changes,"registry"):
                from .reuse_grant import refresh
                try:
                    refresh(self.host.changes,self.reuse_seen,self.publish)
                except Exception as exc:
                    logging.warning("Member reuse is unavailable (%s)",type(exc).__name__)
        signatures = self._signatures()
        wb = self.host.workbench
        for path in wb.root.glob("g-*/meta.json"):
            gid = path.parent.name
            if continuation is not None and not continuation.ready(gid):
                continue
            marker = None
            try:
                marker = path.stat().st_mtime_ns, signatures
                if self.seen.get(gid) == marker:
                    continue
                self._step(gid, signatures)
                self.seen[gid] = marker
                if gid in self.attention:
                    self.attention.discard(gid)
                    self.publish({"goalId": gid})
            except Busy:
                logging.debug("Order %s has an active writer. Will retry on next scan.", gid)
                continue
            except Exception as exc:
                # One invalid order cannot stall unrelated goals. Notify once,
                # and wait for a changed input instead of retrying a side effect.
                try:
                    self.host._check_goal(gid)
                except Exception:
                    self.seen[gid] = marker
                    continue
                if gid not in self.attention:
                    logging.warning("Delivery paused for %s (%s)", gid, type(exc).__name__)
                    self.attention.add(gid)
                    self.publish({"goalId": gid})
                self.seen[gid] = marker


@contextmanager
def running(host, publish):
    stop = threading.Event()
    flow = AutoFlow(host, publish)
    host.auto_flow = flow

    def watch():
        while not stop.wait(0.75):
            try:
                flow.tick()
            except OSError:
                logging.warning("Review inbox changed during scan")

    thread = threading.Thread(target=watch, name="project-review")
    thread.start()
    try:
        with (host.changes.queue.serve(publish) if hasattr(host,"changes") else nullcontext()):
            yield
    finally:
        stop.set()
        thread.join()
        del host.auto_flow
