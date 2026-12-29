"""Process loss with real Rust receipts, GenOrg, SQLite and offline project grants."""
import multiprocessing
import os
import unittest
from unittest.mock import patch

from . import test_project_host
from .reconcile import recover_after_restart


def _open(root, ref):
    f = test_project_host.Project()
    f.root, f.ref = root, ref
    f.project, f.refs = root / "project", root / "records"
    plan = f.resolve(ref)
    f.index = plan["index_ref"]
    f.allowed = {f.index, *plan["jobs"][0]["sources"]}
    f.per_unit = {"file-1": plan["jobs"][0]["sources"], "index": [f.index]}
    f.options, f.lead, f.signed = {}, None, False
    f.open()
    return f


def _crash(root, ref, cut):
    f = _open(root, ref)
    invoke, save = f.core._invoke, f.wb.save

    def lose_result(*args):
        invoke(*args)
        os._exit(19)

    def stop_after_save(meta):
        save(meta)
        if cut == "review":
            if meta["status"] == "awaiting_review":
                os._exit(19)
        elif any(r["phase"] == cut for r in meta.get("delegation", {}).get("history", [])):
            os._exit(19)

    if cut == "runtime":
        f.core._invoke = lose_result
    else:
        f.wb.save = stop_after_save
    f.core.submit(ref, request_id="restart")


class ProjectRestart(unittest.TestCase):
    def restart(self, cut):
        f = test_project_host.Project()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(f.root / "ledger.db"), STAGE_E_MODEL_ALLOW_PAID="0"))
        ref = f.store("plan", dict(objective="处理项目资料", org_id="org", project_id="p",
                                   policy_version=1, jobs=f.hash_jobs(1), index_ref=f.index))
        proc = multiprocessing.get_context("spawn").Process(target=_crash, args=(f.root, ref, cut))
        proc.start()
        proc.join(25)
        if proc.is_alive():
            proc.kill()
            proc.join()
        self.assertEqual(proc.exitcode, 19)
        self.f = _open(f.root, ref)
        self.addCleanup(self.f.doCleanups)
        self.wb, self.core = self.f.wb, self.f.core
        self.gid = self.wb.list_goals()[0]["id"]
        self.before = self.wb.meta(self.gid)
        self.raw = {p: p.read_bytes() for p in self.f.raw()}
        self.assertEqual(len(self.raw), 1)

    def budget_state(self):
        from .batch2_dispatch import call
        from .org_bridge import restore_lease
        rec = self.before["delegation"]["history"][0]
        return call(self.core.ports, self.core.key(restore_lease(rec).appointment.ticket), "B", "lookup")["state"]

    def assert_fenced(self, state):
        self.assertEqual(recover_after_restart(self.wb), [])
        for view in (self.core.advance(self.gid), self.core.submit(self.f.ref, request_id="restart")):
            self.assertEqual(view["status"], state)
            self.assertFalse(view["task_passed"])
        self.assertEqual(self.wb.meta(self.gid)["attempts"], {"file-1": 1})
        self.assertEqual(self.raw, {p: p.read_bytes() for p in self.f.raw()})

    def test_interrupted_after_rust_receipt(self):
        self.restart("runtime")
        self.assertEqual(self.budget_state(), "sending")
        self.assertEqual(recover_after_restart(self.wb), [{"goalId": self.gid, "runningToUnknown": ["file-1"]}])
        self.assertEqual(self.budget_state(), "held")
        meta = self.wb.meta(self.gid)
        self.assertEqual(self.wb.kstatus(meta)["file-1"], "unknown")
        self.assertEqual(meta["delegation"]["history"][0]["phase"], "unknown")
        self.assert_fenced("needs_reconcile")

    def test_received_but_unpublished(self):
        self.restart("started")
        recover_after_restart(self.wb)
        rec = self.wb.meta(self.gid)["delegation"]["history"][0]
        self.assertEqual(self.budget_state(), "settled")
        self.assertEqual(rec["receiver"], self.before["delegation"]["history"][0]["receiver"])
        self.assertEqual(rec["phase"], "unknown")
        self.assert_fenced("needs_reconcile")

    def test_pending_review_before_settlement_confirmation(self):
        self.restart("awaiting_review")
        recover_after_restart(self.wb)
        self.assertEqual(self.wb.meta(self.gid)["status"], "needs_reconcile")
        self.assert_fenced("needs_reconcile")

    def test_settled_pending_review_preserved(self):
        self.restart("review")
        self.assertEqual(recover_after_restart(self.wb), [])
        self.assertEqual(self.wb.meta(self.gid), self.before)
        self.assert_fenced("awaiting_review")

    def test_busy_or_revoked_host_cannot_recover(self):
        import fcntl
        self.restart("runtime")
        with (self.wb.gdir(self.gid) / ".delegation.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(recover_after_restart(self.wb), [])
        with patch.object(self.core, "authorize_plan", return_value=False):
            self.assertEqual(recover_after_restart(self.wb), [])
        self.assertEqual(self.wb.meta(self.gid), self.before)
        self.assertEqual(len(recover_after_restart(self.wb)), 1)
        self.assert_fenced("needs_reconcile")
