"""Exercise real Rust-backed channels and leases, without manufacturing a review or model reply."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue, orca_lanes as app, orca_lanes_store as store, personal_space
from .dialogue_store import Conflict, now


def pending():
    return dict(schema="orca-evidence/v1",at=now()-10,expires=now()+180000,phase="ready",
                planRevision=1,dispatchCount=0,files=[],steps=[
                    dict(action="research",seat="bing.1",state="ready",revision=1,repairs=0,depends=[]),
                    dict(action="document",seat="li_ritual.1",state="waiting",revision=1,repairs=0,depends=[0])])


def selected(raw):
    return dict(name="orca-evidence.json",size=len(raw),data=b64encode(raw).decode(),snapshot=sha256(raw).hexdigest())


class Lanes(TestCase):
    def setUp(self):
        self.home,self.out=(Path(self.enterContext(TemporaryDirectory())) for _ in range(2))
        self.sample=self.out/"orca-evidence.json"
        self.raw=json.dumps(pending(),ensure_ascii=False).encode()
        self.sample.write_bytes(self.raw)
        self.pin=sha256(self.raw).hexdigest()
        self.open(True)
        self.folder=self.host.root/"orca-lanes"/self.pin
        self.order=dict(op="queue",seal=self.inspect()["seal"])

    def open(self,create):
        self.host=personal_space.open_space(self.home,create=create)
        self.service=dialogue.Dialogue(self.host)
        self.addCleanup(self.service.close)
        self.wb=self.host.workbench
        self.wb.legacy_source=self.out
        self.wb.orca_evidence_sha256=self.pin

    def inspect(self,**kw):
        return app.handle(self.service,dict(op="inspect",**kw))

    def dispatch(self,op,previous=None,**kw):
        return app.handle(self.service,dict(op=op,seal=(previous or self.inspect())["seal"],**kw))

    def queue(self):
        return app.handle(self.service,self.order)

    def test_native_receipts_are_durable_and_at_most_once(self):
        self.assertFalse(self.folder.exists())
        view=self.queue()
        self.assertTrue(all(row["state"]=="queued" for row in view["lanes"]))
        with self.assertRaises(Conflict):
            self.queue()
        first=self.dispatch("run",view,lane="stream")
        with self.assertRaises(Conflict):
            self.dispatch("run",view,lane="stream")
        self.assertIn("1 项仍等前置步骤",first["lanes"][3]["report"]["summary"])
        result=self.dispatch("runAll",first)
        self.assertFalse(result["liveDispatch"] or result["actionAllowed"])
        self.assertEqual(len({r["receipt"] for r in result["lanes"]}),6)
        self.assertTrue(all(r["state"]=="completed" and r["attempts"]==1 for r in result["lanes"]))
        self.assertEqual(first["lanes"][3],result["lanes"][3])
        self.assertNotIn("lease",json.dumps(result))
        self.assertNotIn(str(self.home),json.dumps(result))
        primary=self.folder/"channel-tasks.json"
        before=primary.read_bytes()
        bridge=store._bridge(self.folder)
        self.assertEqual({c["lead"] for c in bridge.channel.list_channels()},set(app.LINES))
        for row in result["lanes"]:
            task=bridge.channel.get_task(row["task"])
            self.assertEqual(task["owner"],row["key"])
            self.assertEqual(task["result"]["claimRevision"],task["revision"]-1)
            self.assertEqual(task["result"]["snapshot"],self.pin)
            self.assertEqual(bridge.machine.get(row["task"])["result"],task["result"])
        self.service.close()
        self.open(False)
        restored=self.inspect()
        self.assertNotEqual(restored["seal"],result["seal"])
        self.assertEqual(restored["lanes"],result["lanes"])
        with self.assertRaises(Conflict):
            self.dispatch("runAll",restored)
        self.assertEqual(primary.read_bytes(),before)
        self.assertEqual(self.sample.read_bytes(),self.raw)

    def test_pause_and_resume_preserve_finished_work(self):
        result=self.dispatch("run",self.queue(),lane="kernel")
        paused=self.dispatch("pause",result)
        self.assertEqual(sum(r["state"]=="paused" for r in paused["lanes"]),5)
        with self.assertRaises(Conflict):
            self.dispatch("run",paused,lane="main")
        resumed=self.dispatch("resume",paused)
        self.assertEqual(resumed["lanes"][2],result["lanes"][2])
        self.assertEqual(sum(r["state"]=="queued" for r in resumed["lanes"]),5)

    def test_preempted_worker_cannot_publish(self):
        initial=store.work
        def preempt(*args):
            self.dispatch("pause")
            return initial(*args)
        with patch.object(store,"work",preempt),self.assertRaises(Conflict):
            self.dispatch("run",self.queue(),lane="main")
        self.assertEqual(self.inspect()["lanes"][0]["state"],"paused")
        restored=self.dispatch("run",self.dispatch("resume"),lane="main")
        self.assertEqual(restored["lanes"][0]["attempts"],2)

    def test_timeout_requires_explicit_recovery_and_fences_old_worker(self):
        self.queue()
        bridge=store._bridge(self.folder)
        node=bridge.claim_next("local-review-main",owner="main")
        with patch.object(store,"time",return_value=time()+store.LEASE+1):
            expired=self.inspect()
            self.assertEqual(expired["lanes"][0]["state"],"timeout")
            with self.assertRaises(Conflict):
                self.dispatch("run",expired,lane="main")
            self.dispatch("resume",expired)
        with self.assertRaises(store.TaskStateError):
            bridge.complete(node["id"],"late",node["lease_token"])
        row=self.dispatch("run",lane="main")["lanes"][0]
        self.assertEqual((row["attempts"],row["state"]),(2,"completed"))

    def test_orphaned_channel_start_is_never_replayed_automatically(self):
        view=self.queue()
        store._bridge(self.folder).channel.start(view["lanes"][0]["task"])
        row=self.inspect()["lanes"][0]
        self.assertEqual((row["state"],row["attempts"]),("interrupted",0))
        self.assertEqual(self.dispatch("resume")["lanes"][0]["state"],"queued")

    def test_failed_work_and_recovery(self):
        def unavailable(_):
            raise OSError("private-path")
        with patch.dict(store.CHECKS,main=unavailable):
            result=self.dispatch("runAll",self.queue())
        self.assertEqual(result["lanes"][0]["state"],"failed")
        self.assertNotIn("private-path",str(result))
        self.assertEqual([r["attempts"] for r in result["lanes"]],[1,0,0,0,0,0])
        self.assertEqual(self.dispatch("run",self.dispatch("resume"),lane="main")["lanes"][0]["attempts"],2)

    def test_private_owner_and_current_mount_required(self):
        with patch.object(self.host,"personal_space",False),self.assertRaises(Refusal):
            self.queue()
        self.wb.legacy_source=Path(self.enterContext(TemporaryDirectory()))
        (self.wb.legacy_source/self.sample.name).write_bytes(self.raw)
        with self.assertRaises(Conflict):
            self.queue()
        self.wb.legacy_source=self.out
        self.sample.write_bytes(self.raw+b" ")
        with self.assertRaises(Conflict):
            self.queue()
        self.assertFalse(self.folder.exists())

    def test_changed_source_cannot_receive_a_late_receipt(self):
        original=store.work
        def replace(*args):
            self.sample.write_bytes(self.raw+b" ")
            return original(*args)
        with patch.object(store,"work",replace),self.assertRaises(Conflict):
            self.dispatch("run",self.queue(),lane="kernel")
        self.assertIsNone(store._bridge(self.folder).channel.list_tasks(owner="kernel")[0]["result"])

    def test_manual_copy_needs_matching_fresh_scope_and_no_extra_fields(self):
        attachment=selected(self.raw)
        with self.assertRaises(Conflict):
            self.inspect(selected=attachment)
        self.wb.orca_evidence_sha256=None
        self.assertFalse(self.inspect()["connected"])
        view=self.inspect(selected=attachment)
        self.assertEqual(view["mode"],"copy")
        other=selected(self.raw+b" ")
        with self.assertRaises(Conflict):
            self.dispatch("queue",view,selected=other)
        for forged in [dict(attachment,snapshot="0"*64),dict(attachment,raw="x"),
                       selected(json.dumps(dict(pending(),expires=now()-1)).encode()),
                       selected(json.dumps(dict(pending(),secret="x")).encode())]:
            with self.assertRaises(Conflict):
                self.inspect(selected=forged)
        view=self.dispatch("queue",view,selected=attachment)
        with self.assertRaises(Conflict):
            self.dispatch("run",view,selected=attachment,lane="external")
        with self.assertRaises(Conflict):
            self.dispatch("run",view,selected=attachment,lane="main",command="other")
        done=self.dispatch("runAll",view,selected=attachment)
        self.assertTrue(all(r["state"]=="completed" for r in done["lanes"]))
        self.assertFalse(self.inspect()["connected"])

    def test_missing_or_modified_original_ledger_is_not_recreated(self):
        self.dispatch("run",self.queue(),lane="main")
        path=self.folder/"channel-tasks.json"
        current=json.loads(path.read_bytes())
        current["tasks"]["t-0001"]["result"]["summary"]="tampered"
        path.write_text(json.dumps(current))
        with self.assertRaises(Conflict):
            self.inspect()
        path.rename(self.folder/"other")
        with self.assertRaises(Conflict):
            self.queue()
        path.symlink_to(self.folder/"other")
        with self.assertRaises(Conflict):
            self.inspect()

    def test_math_is_diagnostic_only(self):
        for text,n in (("算式：120 - (3 * 25 + 25) = 30",1),("算式：120 - (3 * 25 + 25) = 20",0)):
            raw=text.encode()
            result=store.CHECKS["kernel"](dict(files=[dict(kind="txt",size=len(raw),
                                                   revision=2,base64=b64encode(raw).decode())]))
            self.assertEqual(len(result["issues"]),n)
            self.assertNotIn("通过",result["summary"])

    def test_revoked_grant_stops_an_inflight_worker_and_invalidates_prior_views(self):
        self.host.dialogue=self.service
        first=self.dispatch("run",self.queue(),lane="main")
        path=self.host.root.parent/"DELIBERATIONS_REVOKED"
        worker=store.work
        def revoke(*args):
            result=worker(*args)
            path.touch(exist_ok=False)
            return result
        with patch.object(store,"work",revoke),self.assertRaises(Refusal):
            self.dispatch("run",first,lane="research")
        bridge=store._bridge(self.folder)
        self.assertEqual(bridge.channel.list_tasks(owner="main")[0]["state"],"completed")
        self.assertIsNone(bridge.channel.list_tasks(owner="research")[0]["result"])
        path.rename(path.with_name("test-revocation-record"))
        with self.assertRaises(Conflict):
            self.dispatch("run",first,lane="stream")
        self.assertEqual(self.inspect()["lanes"][0]["receipt"],first["lanes"][0]["receipt"])

    def test_explicit_order_requires_actual_owner_ledger_and_exclusive_input(self):
        self.host.dialogue=self.service
        self.service.handle("goals",None)
        order=dict(id=str(uuid4()),snapshot=self.pin)
        with self.assertRaises(Conflict):
            self.inspect(ownerOrder=order)
        self.wb.orca_evidence_sha256=None
        for attempted in (dict(ownerOrder=order),dict(ownerOrder=dict(order,id="../outside")),
                          dict(ownerOrder=dict(order,path=str(self.out))),
                          dict(ownerOrder=order,selected=selected(self.raw))):
            with self.assertRaises(Conflict):
                self.inspect(**attempted)
        with self.assertRaises(Conflict):
            app.handle(self.service,dict(op="review",selected=selected(self.raw),seal=self.order["seal"]))
        self.assertFalse(self.folder.exists())
