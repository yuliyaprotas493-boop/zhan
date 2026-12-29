"""Only disposable, owner-selected projections. No external collector or account."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, dialogue_store, personal_space, source_watch as watch


def iso(time_ms):
    return datetime.fromtimestamp(time_ms/1000, timezone.utc).isoformat()


def find(view, key):
    return next(row for row in view["rows"] if row["key"] == key)


class SourceWatch(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.host.workbench.legacy_source = self.root
        self.service = dialogue.Dialogue(self.host)
        self.clock = 1_800_000_000_000
        self.enterContext(patch.object(watch,"now",side_effect=lambda:self.clock))

    def put(self, key, **doc):
        path = self.root/watch._FILES[key][1]
        path.write_text(json.dumps(doc, ensure_ascii=False))
        return path

    def sample(self):
        view = watch.handle(self.service,None)
        self.assertIs(view["actionAllowed"],False)
        self.assertIs(view["liveDispatch"],False)
        return view

    def test_opt_in_scope_checked_before_and_after(self):
        self.host.workbench.legacy_source = None
        with patch.object(watch,"read_snapshot",side_effect=AssertionError):
            self.assertFalse(self.sample()["connected"])
            self.assertFalse(hasattr(self.service,"source_watch"))
        self.host.workbench.legacy_source = self.root
        self.assertFalse(self.sample()["watching"])
        with self.assertRaises(dialogue_store.Conflict):
            watch.handle(self.service, {"file":"unselected"})
        self.host.personal_space = False
        with self.assertRaises(Refusal):
            self.sample()
        self.host.personal_space = True
        with patch.object(self.host.deliberations,"authorize",side_effect=[True,False]):
            with self.assertRaises(Refusal):
                self.sample()

    def test_age_within_and_beyond_limit_ignores_mtime_and_cached_age(self):
        stamp = iso(self.clock-120_000)
        file = self.put("export",schema="console-attention/v1",generated_at=stamp,
                        channels=[],tasks=[],attention=[])
        initial = file.read_bytes()
        before = self.sample()
        self.assertEqual(find(before,"export")["state"],"current")
        self.clock += 1
        after = self.sample()
        self.assertEqual(find(after,"export")["state"],"stale")
        self.assertEqual(after["history"][0]["before"],"current")
        os.utime(file,None)
        self.assertEqual(self.sample()["history"],after["history"])
        self.assertEqual(file.read_bytes(),initial)
        self.assertEqual(list(self.root.iterdir()),[file])

    def test_empty_or_lost_directory_never_exposes_cached_rows(self):
        self.root.chmod(0o750)
        empty = self.sample()
        self.assertTrue(empty["error"])
        self.assertFalse(empty["watching"])
        self.root.chmod(0o700)
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        self.assertTrue(self.sample()["watching"])
        self.root.chmod(0o750)
        lost = self.sample()
        self.assertTrue(lost["watching"])
        self.assertFalse(lost["rows"] or lost["history"] or lost["checks"] or lost["search"])
        self.assertNotIn(str(self.root),str(lost))
        self.root.chmod(0o700)
        active = self.sample()
        self.assertEqual([h["after"] for h in active["history"]],["current","interrupted"])

    def test_invalid_timestamp_or_state_does_not_break_independent_sources(self):
        current = iso(self.clock)
        self.put("quota",fetched_at=current,providers=[dict(ok="true")])
        self.put("cost",generatedAt=current,ledgerRows=1)
        self.put("context",generatedAt=iso(0),sessions=[])
        self.put("search",schema="console-realtime-search/v1",generatedAt=current,events=[],
                 sources=[dict(name="旧",status="ok",lastCheckedAt=iso(-1)),
                          dict(name="新",status="ok",lastCheckedAt=current,stale=None)])
        self.put("loop",schema="snapshot-loop/v1",lastOkAt=current,lastCycleAt=iso(self.clock+1))
        view = self.sample()
        self.assertEqual([find(view,k)["state"] for k in ("quota","cost","context","search","loop")],
                         ["warning","current","unknown","warning","future"])
        self.assertIsNone(find(view,"context")["at"])
        self.assertEqual([s["status"] for s in view["search"]["sources"]], ["unknown","unknown"])
        self.assertIsNone(view["search"]["sources"][0]["at"])

    def test_interruption_and_recovery_then_reset_on_switch_or_restart(self):
        cost = self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        self.sample()
        withdrawn = cost.rename(self.root/"not-selected")
        gone = self.sample()
        self.assertTrue(gone["watching"])
        self.assertEqual(find(gone,"cost")["state"],"interrupted")
        self.assertEqual(gone["history"][0]["after"],"interrupted")
        withdrawn.rename(cost)
        active = self.sample()
        self.assertEqual(active["history"][0]["after"],"current")
        self.assertEqual(len(active["history"]),2)
        with TemporaryDirectory() as other:
            self.host.workbench.legacy_source = Path(other)
            self.assertFalse(self.sample()["history"])
        self.host.workbench.legacy_source = self.root
        self.service = dialogue.Dialogue(self.host)
        self.assertFalse(self.sample()["history"])

    def test_freshness_and_loop_only_use_safe_fields(self):
        stamp = iso(self.clock)
        self.put("probe", schema="freshness-probe/v1",at=stamp,level="ok",writers=[dict(cmd="PRIVATE")],
                 checks=[dict(name="singleWriter",level="alarm",detail="PRIVATE"),
                         dict(name="/PRIVATE",level="warn",ageSec=301.1)])
        self.put("loop", schema="snapshot-loop/v1",lastOkAt=stamp,lastCycleAt=stamp,
                 lastError="PRIVATE",cycles=318,consecutiveFailures=4,stale=True,pid=5687)
        view = self.sample()
        self.assertEqual(find(view,"probe")["state"],"failed")
        self.assertEqual(find(view,"loop")["state"],"failed")
        self.assertIn("4 次",find(view,"loop")["reason"])
        self.assertEqual(view["checks"][1]["age"],301)
        for secret in ("PRIVATE", "5687", "cmd"):
            self.assertNotIn(secret,str(view))

    def test_realtime_event_and_source_privacy_no_fake_process(self):
        current = iso(self.clock)
        self.put("search",schema="console-realtime-search/v1",generatedAt=current,pending=2,
                 daemon=dict(running=True,cmd="PRIVATE"),stateDir="PRIVATE",
                 sources=[dict(name="订阅",type="feed",status="nochange",lastCheckedAt=iso(self.clock-1_801_000),
                               interval=120,items=3,stale=False,lastCheckedAgeSec=0),
                          dict(name="https://PRIVATE",status="error",lastError="PRIVATE",fails=2)],
                 events=[dict(source="订阅",kind="page_changed",at=current,diff="PRIVATE"),
                         dict(source="PRIVATE",kind="new_entry",at=current,title="PRIVATE")])
        view = self.sample()
        self.assertEqual(find(view,"search")["state"],"warning")
        self.assertEqual([s["status"] for s in view["search"]["sources"]],["stale","error"])
        self.assertEqual([e["name"] for e in view["search"]["events"]],["","订阅"])
        self.assertNotIn("PRIVATE",str(view))
        self.assertNotIn("running",str(view))

    def test_expiry_keeps_the_reported_daemon_reason(self):
        self.put("search",schema="console-realtime-search/v1",generatedAt=iso(self.clock),stale=True,
                 daemon=dict(running=False,cmd="PRIVATE"),sources=[],events=[])
        item=find(self.sample(),"search")
        self.assertEqual(item["state"],"stale")
        self.assertIn("上次采集时未检测到搜查进程",item["reason"])
        self.assertNotIn("PRIVATE",str(item))

    def test_queue_ledger_and_malformed_documents_are_independent(self):
        self.put("queue", entries=[dict(id="q",updatedAt=iso(self.clock))])
        self.put("ledger",schema_version=1,channels={},tasks={},attention={})
        self.put("cost",generatedAt=iso(self.clock+1),ledgerRows=3)
        self.put("context",generatedAt=iso(self.clock),sessions=[])
        self.put("probe",schema="future",at=iso(self.clock))
        self.put("search",schema="console-realtime-search/v1",sources=None,events=[])
        src = self.put("quota",fetched_at=iso(self.clock),providers=[dict(ok=True)])
        view = self.sample()
        self.assertEqual([find(view,key)["state"] for key in ("queue","ledger","cost","context","probe","search","quota")],
                         ["unknown","unknown","future","current","invalid","invalid","current"])
        previous = src.rename(self.root/"hidden")
        src.symlink_to(previous)
        self.assertEqual(find(self.sample(),"quota")["state"],"invalid")

    def test_failed_and_expired_envelopes_never_promote_a_document(self):
        at = iso(self.clock)
        base = dict(schema="console-envelope/v1",writer_id="refresh",mode="live",seq=1,
                    source_ok=True,ttl_sec=60,updated_at=at)
        for change,state in (({},"current"), ({"updated_at":iso(self.clock-61_000)},"stale"),
                             ({"writer_id":"other"},"failed"), ({"source_ok":False},"failed"),
                             ({"updated_at":iso(self.clock+5_000)},"future"), ({"ttl_sec":9000},"failed")):
            self.put("quota", fetched_at=at,providers=[dict(ok=True)],_envelope=dict(base,**change))
            self.assertEqual(find(self.sample(),"quota")["state"],state)

    def test_one_sampler_for_concurrent_views_and_bounded_history(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=8)
        with patch.object(watch,"read_snapshot",wraps=watch.read_snapshot) as read:
            with ThreadPoolExecutor(4) as pool:
                views = list(pool.map(lambda _:self.sample(),range(12)))
            self.assertEqual(read.call_count,1)
            self.assertTrue(all(find(v,"cost")["state"]=="current" for v in views))
        for i in range(86):
            self.put("cost",generatedAt=iso(self.clock),ledgerRows=8,refreshFailed=i%2==0)
            view = self.sample()
        self.assertEqual(len(view["history"]),80)
        self.assertEqual(view["history"][0]["after"],"current")
