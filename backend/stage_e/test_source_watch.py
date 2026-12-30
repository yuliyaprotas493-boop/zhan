"""Only disposable, owner-selected projections. No external collector or account."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, dialogue_store, personal_space, source_watch as watch


def iso(time_ms):
    return datetime.fromtimestamp(time_ms/1000, timezone.utc).isoformat()


def find(view, key):
    return next(row for row in view["rows"] if row["key"] == key)


class ClockedStop(Event):
    """Drive the real worker without sleeping for successive 30-second deadlines."""
    def __init__(self):
        super().__init__()
        self.idle = Event()
        self.pulse = Event()

    def wait(self, timeout=None):
        self.interval = timeout
        self.idle.set()
        self.pulse.wait()
        self.pulse.clear()
        return self.is_set()

    def set(self):
        super().set()
        self.pulse.set()

    def tick(self):
        if not self.idle.wait(5) or self.interval != 30:
            raise AssertionError("Expected one sleeping 30-second worker")
        self.idle.clear()
        self.pulse.set()


class SourceWatch(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.host.workbench.legacy_source = self.root
        self.service = dialogue.Dialogue(self.host)
        self.clock = 1_800_000_000_000
        self.enterContext(patch.object(watch,"now",side_effect=lambda:self.clock))
        self.addCleanup(self.service.close)

    def put(self, key, **doc):
        path = self.root/watch._FILES[key][1]
        path.write_text(json.dumps(doc, ensure_ascii=False))
        return path

    def sample(self):
        view = watch.handle(self.service,None)
        self.assertIs(view["actionAllowed"],False)
        self.assertIs(view["liveDispatch"],False)
        return view

    def five(self):
        stamp = iso(self.clock-5000)
        return dict(sessions=dict(generatedAt=stamp, counts=dict(running=3,active=1,unverified=0)),
                    feed=dict(updatedAt=stamp, dataStatus=dict(running=1)),
                    mirror=dict(generatedAt=stamp),
                    snapshot=dict(generatedAt=stamp,working=dict(sessionsRunning=3)),
                    published=dict(generatedAt=stamp))

    def test_five_records_are_one_shot_and_do_not_need_a_mount(self):
        self.host.workbench.legacy_source = None
        with patch.object(watch, "read_snapshot", side_effect=AssertionError("unrequested read")):
            response = watch.handle(self.service, dict(op="probe", samples=self.five()))
        self.assertIs(response["actionAllowed"],False)
        self.assertIs(response["liveDispatch"],False)
        report = response["report"]
        self.assertEqual(report["level"], "alarm")
        self.assertNotIn("writers", report)
        self.assertEqual(report["running"], dict(sessions=3,feed=1,snapshot=3))
        levels = {c["name"]:c["level"] for c in report["checks"]}
        self.assertEqual(levels["runningConsistency"],"alarm")
        self.assertEqual(levels["writerUnverified"],"warn")
        self.assertIsNone(getattr(self.service, "source_watch", None))
        self.assertIsNone(self.host.workbench.legacy_source)
        self.host.workbench.legacy_source = self.root
        self.put("probe",**report)
        view=self.sample()
        row=find(view,"probe")
        self.assertNotIn("counts",row)
        self.assertIn("在跑人数　会话 3 · 动态 1 · 总览 3",row["note"])
        self.assertIn("采集进程数量与身份未核对",str(view["checks"]))
        self.assertNotIn("采集进程 0",str(view))
        self.assertRaises(watch.LegacyInvalid,watch._document,"probe",dict(report,writers=[]))

    def test_five_records_do_not_interrupt_or_reuse_a_running_watch(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        sampling=self.begin()
        before = sampling.latest
        samples=self.five()
        samples["sessions"]["counts"].pop("active")
        samples["feed"] = {}
        reply=watch.handle(self.service,dict(op="probe",samples=samples))["report"]
        self.assertIsNone(reply["running"]["feed"])
        levels={c["name"]:c["level"] for c in reply["checks"]}
        self.assertEqual(levels["sessionsFormat"],"alarm")
        self.assertEqual(levels["feed"],"alarm")
        self.assertEqual(levels["runningUnknown"],"warn")
        self.assertIs(sampling.latest,before)
        self.assertTrue(sampling.worker.is_alive())

    def test_five_records_reject_extra_fields_or_revoked_permission(self):
        samples=self.five()
        for invalid in ({},dict(samples,workers={}),dict(samples,feed=dict(cmd="private")),
                        dict(samples,feed=dict(updatedAt="private")),
                        dict(samples,sessions=dict(counts=dict(running=True))),
                        dict(samples,mirror={"generatedAt":123})):
            with self.assertRaises(dialogue_store.Conflict) as caught:
                watch.handle(self.service,dict(op="probe",samples=invalid))
            self.assertNotIn("private",str(caught.exception))
        body=dict(op="probe",samples=samples)
        self.assertRaises(dialogue_store.Conflict,watch.handle,self.service,dict(body,root="private"))
        with patch.object(self.service,"check",side_effect=[object(),object()]):
            self.assertRaises(Refusal,watch.handle,self.service,body)
        with patch.object(self.host,"personal_space",False):
            self.assertRaises(Refusal,watch.handle,self.service,body)

    def begin(self):
        scope = self.sample()["monitor"]["scope"]
        with patch.object(watch,"Event",ClockedStop):
            view = watch.handle(self.service,dict(op="start",scope=scope))
        self.assertTrue(view["monitor"]["active"])
        return self.service.source_watch

    def test_only_explicit_same_scope_start_and_single_sleeper(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        with patch.object(watch,"read_snapshot",wraps=watch.read_snapshot) as read:
            m = self.sample()["monitor"]
            self.assertFalse(m["active"])
            self.assertIsNone(self.service.source_watch.worker)
            start = dict(op="start",scope=m["scope"])
            for body in ({"op":"start"}, dict(start,interval=1), dict(start,scope="wrong"), {"op":"stop","all":True}):
                with self.assertRaises(dialogue_store.Conflict):
                    watch.handle(self.service,body)
            with ThreadPoolExecutor(4) as pool:
                views = list(pool.map(lambda _:watch.handle(self.service,start),range(4)))
            self.assertTrue(all(v["monitor"]["active"] and v["monitor"]["cycles"]==1 for v in views))
            self.assertEqual(read.call_count,1)
        worker = self.service.source_watch.worker
        self.assertTrue(worker.is_alive())
        stopped = watch.handle(self.service,dict(op="stop"))
        self.assertFalse(stopped["monitor"]["active"])
        self.assertFalse(worker.is_alive())
        with self.assertRaises(dialogue_store.Conflict):
            watch.handle(self.service,start)
        self.assertFalse(watch.handle(dialogue.Dialogue(self.host),None)["monitor"]["active"])

    def test_background_failure_and_recovery_without_open_view(self):
        stamp = iso(self.clock)
        path = self.put("loop",schema="snapshot-loop/v1",lastOkAt=stamp,cycles=1)
        original = path.read_bytes()
        monitor = self.begin()
        with patch.object(self.service,"changed") as changed:
            self.clock += 30_000
            path.write_text("PRIVATE")
            monitor.halt.tick()
            self.assertTrue(monitor.halt.idle.wait(5))
            self.assertEqual((monitor.cycles,monitor.failures,monitor.last_ok),(2,1,self.clock-30_000))
            self.clock += 30_000
            path.write_bytes(original)
            monitor.halt.tick()
            self.assertTrue(monitor.halt.idle.wait(5))
            self.assertEqual(changed.call_count,2)
            self.clock += 90_000
            monitor.halt.tick()
            self.assertTrue(monitor.halt.idle.wait(5))
        view = self.sample()
        health = view["monitor"]
        self.assertEqual((health["cycles"],health["failures"],health["lastAt"]),(4,0,self.clock))
        self.assertEqual(health["recoveredAt"],self.clock-90_000)
        self.assertEqual([h["after"] for h in view["history"]],["stale","current","invalid"])
        self.assertIn("snapshot-loop-live.json",view["history"][0]["reason"])
        self.assertIn("120 秒",view["history"][0]["reason"])
        self.assertEqual(find(view,"loop")["at"],self.clock-150_000)
        self.assertNotIn("PRIVATE",str(view))
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(list(self.root.iterdir()),[path])

    def test_offline_original_directory_recovers_without_a_foreground_rescan(self):
        path = self.put("cost",generatedAt=iso(self.clock),ledgerRows=2)
        monitor = self.begin()
        pin = self.root.stat()
        status = dict(op="status",scope=monitor.ticket)
        with TemporaryDirectory() as folder:
            original = self.root.rename(Path(folder)/"offline")
            try:
                self.clock += 30000
                monitor.halt.tick()
                self.assertTrue(monitor.halt.idle.wait(5))
                with patch.object(watch,"_read",side_effect=AssertionError("status must never rescan")):
                    lost = watch.handle(self.service,status)
                    self.assertTrue(lost["error"] and lost["monitor"]["active"])
                    self.assertEqual((monitor.cycles,monitor.failures),(2,1))
                    for key in ("rows","lines","checks","search","history"):
                        self.assertFalse(lost[key])
                    self.assertFalse(monitor.cache)
                    self.clock += 30000
                    original.rename(self.root)
                    self.assertTrue(os.path.samestat(pin,self.root.stat()))
                    # The old clock cannot become current until the worker reads again.
                    self.put("cost",generatedAt=iso(self.clock),ledgerRows=3)
                    self.assertTrue(watch.handle(self.service,status)["error"])
                    self.assertEqual(monitor.cycles,2)
            finally:
                if original.exists():
                    original.rename(self.root)
        data = path.read_bytes()
        monitor.halt.tick()
        self.assertTrue(monitor.halt.idle.wait(5))
        with patch.object(watch,"_read",side_effect=AssertionError):
            back = watch.handle(self.service,status)
            self.assertEqual((monitor.cycles,monitor.failures,monitor.recovered),(3,0,self.clock))
            self.assertEqual(back["monitor"]["scope"],status["scope"])
            self.assertEqual(find(back,"cost")["at"],self.clock)
            self.assertEqual([(h["name"],h["after"]) for h in back["history"]],
                             [("快照目录","current"),("快照目录","interrupted")])
            self.assertEqual(watch.handle(self.service,status),back)
        self.assertEqual(path.read_bytes(),data)
        watch.handle(self.service,{"op":"stop"})
        with self.assertRaises(dialogue_store.Conflict):
            watch.handle(self.service,status)
        self.assertFalse(monitor.worker.is_alive())

    def test_stale_observers_and_replacements_cannot_resume_the_original_watch(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        monitor = self.begin()
        status = dict(op="status",scope=monitor.ticket)
        with self.assertRaises(dialogue_store.Conflict):
            watch.handle(self.service,dict(status,scope="0"*32))
        self.assertTrue(monitor._active())
        with TemporaryDirectory() as other:
            self.root.rename(Path(other)/"old")
            monitor.halt.tick()
            self.assertTrue(monitor.halt.idle.wait(5))
            self.root.mkdir(mode=0o700)
            self.put("cost",generatedAt=iso(self.clock),ledgerRows=77)
            with patch.object(watch,"_read",side_effect=AssertionError):
                with self.assertRaises(dialogue_store.Conflict):
                    watch.handle(self.service,status)
                monitor.worker.join(5)
                self.assertFalse(monitor.worker.is_alive())
                self.assertIsNone(monitor.ticket)
                self.assertIsNone(monitor.recovered)

    def test_permission_loss_stops_retries_instead_of_reading_the_old_projection(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        monitor = self.begin()
        status = dict(op="status",scope=monitor.ticket)
        self.root.chmod(0o750)
        lost = watch.handle(self.service,status)
        self.assertTrue(lost["error"])
        self.assertFalse(lost["monitor"]["active"] or lost["rows"] or monitor.cache)
        self.assertFalse(monitor.worker.is_alive())
        self.root.chmod(0o700)
        with self.assertRaises(dialogue_store.Conflict):
            watch.handle(self.service,status)
        self.assertFalse(self.sample()["monitor"]["active"])

    def test_background_stops_before_reading_replaced_directory(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        monitor = self.begin()
        with TemporaryDirectory() as other:
            moved = self.root.rename(Path(other)/"previous")
            self.root.mkdir(mode=0o700)
            self.put("cost",generatedAt=iso(self.clock),ledgerRows=2)
            with patch.object(watch,"_read") as read:
                monitor.halt.tick()
                monitor.worker.join(5)
                self.assertFalse(monitor.worker.is_alive())
                read.assert_not_called()
            self.assertTrue(moved.exists())
            self.assertEqual(self.sample()["monitor"]["cycles"],0)
            monitor = self.begin()
            self.host.workbench.legacy_source = moved
            with patch.object(watch,"_read") as read:
                monitor.halt.tick()
                monitor.worker.join(5)
                self.assertFalse(monitor.worker.is_alive())
                read.assert_not_called()

    def test_revocation_and_shutdown_wake_sleeping_worker(self):
        self.put("cost",generatedAt=iso(self.clock),ledgerRows=1)
        monitor = self.begin()
        self.assertTrue(monitor.halt.idle.wait(5))
        with patch.object(self.host.deliberations,"authorize",return_value=False):
            with self.assertRaises(Refusal):
                self.service.check()
        monitor.worker.join(5)
        self.assertFalse(monitor.worker.is_alive())
        self.assertFalse(self.sample()["monitor"]["active"])
        monitor = self.begin()
        self.service.close()
        self.assertFalse(monitor.worker.is_alive())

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
        self.assertIn("共 2 项，2 项需核对",find(view,"probe")["note"])
        self.assertEqual(find(view,"loop")["state"],"failed")
        self.assertIn("4 次",find(view,"loop")["reason"])
        self.assertEqual(view["checks"][1]["age"],301)
        for secret in ("PRIVATE", "5687", "cmd"):
            self.assertNotIn(secret,str(view))

    def test_running_figures_are_separate_read_only_counts(self):
        stamp = iso(self.clock)
        report = self.put("probe",schema="freshness-probe/v1",at=stamp,level="warn",writers=[
            dict(pid=742635,cmd="/PRIVATE/collector")],checks=[
            dict(name="sessions",level="ok",ageSec=12),
            dict(name="sessionsFormat",level="ok"),
            dict(name="workers",level="warn",running=["私人名","未展示"],expired=["PRIVATE"]),
            dict(name="workersVsSessions",level="warn",sessionsRunning=3,
                 workersRunningAsof=1,workersRunning=2,detail="/PRIVATE/混合描述"),
            dict(name="unregisteredActivity",level="warn",unmatched=["私人标题"]),
            dict(name="runningConsistency",level="alarm",detail="sessions=742635 feed=443388")])
        sessions = self.put("sessions",schema="console-sessions-live/v1",generatedAt=iso(self.clock-9000),
            sessions=[dict(state=v,sourceFile="/PRIVATE",title="私人标题")
                      for v in ("running","waiting","active","unverified","idle")],
            counts=dict(sessions=5,running=1,active=1))
        queue = self.put("queue",running=443388,entries=[dict(id=str(i),status=s,roomStatus=r,text="私人消息")
            for i,(s,r) in enumerate([("delivered","pending"),("delivered","delivered"),("delivered","done"),
                                     ("queued","pending"),("sending",None),("dead",None),("other",None)])])
        expected = {f:f.read_bytes() for f in (report,sessions,queue)}
        view = self.sample()
        self.assertEqual(find(view,"probe")["counts"],dict(sessionsRunning=3,workersRunningAsof=1,
            workersRunning=2,expired=1,writers=1,unmatched=1))
        self.assertEqual(find(view,"sessions")["counts"],dict(running=1,waiting=1,active=1,unverified=1,
            idle=1,queued=0,failed=0,unknown=0))
        self.assertEqual(find(view,"sessions")["at"],self.clock-9000)
        self.assertEqual(find(view,"queue")["counts"],dict(running=2,queued=1,sending=1,delivered=1,
            failed=0,paused=0,dead=1,cancelled=0,unknown=1))
        self.assertEqual(find(view,"queue")["state"],"unknown")
        for private in ("私人","PRIVATE","742635","443388","sourceFile","未展示"):
            self.assertNotIn(private,str((view,self.service.source_watch.cache)))
        self.assertEqual(expected,{f:f.read_bytes() for f in expected})
        sessions.rename(self.root/"unselected")
        self.assertNotIn("counts",find(self.sample(),"sessions"))
        self.root.chmod(0o750)
        self.assertEqual(self.sample()["rows"],[])
        self.assertFalse(self.service.source_watch.cache)

    def test_probe_never_substitutes_current_workers_or_activity_for_same_time_figures(self):
        pair = dict(name="workersVsSessions",level="ok",workersRunningAsof=0,workersRunning=1,sessionsRunning=0)
        session = dict(name="sessions",level="ok",ageSec=4.2)
        def read(*checks):
            self.put("probe",schema="freshness-probe/v1",at=iso(self.clock),level="warn",
                     checks=[dict(name="sessionsFormat",level="ok"),
                             dict(name="zeroRunningWithActivity",level="warn",active=3),*checks])
            return find(self.sample(),"probe")["counts"]
        self.assertEqual(read(pair,session),dict(workersRunningAsof=0,workersRunning=1,sessionsRunning=0,active=3))
        for inputs in ((pair,), (pair,pair,session), (pair,dict(session,level="warn")),
                       (pair,dict(session,ageSec=-1)),(pair,dict(session,ageSec=True)),
                       (dict(pair,workersRunningAsof=2),session)):
            self.assertNotIn("workersRunningAsof",read(*inputs))
        for value in (True,2.5,-1,2**53,"0",["PRIVATE"]):
            self.assertEqual(read(dict(pair,workersRunningAsof=value,sessionsRunning=value,
                                       workersRunning=value),session),dict(active=3))
        self.assertNotIn("workersRunning",read(pair,session,dict(name="workers",level="ok",running=[])))
        self.put("sessions",schema="console-sessions-live/v1",generatedAt=iso(self.clock),
                 counts=dict(running=True),sessions=[dict(state="running")])
        self.assertEqual(find(self.sample(),"sessions")["state"],"warning")
        self.put("sessions",schema="future",generatedAt=iso(self.clock),sessions=[])
        self.assertNotIn("counts",find(self.sample(),"sessions"))

    def test_watchdog_lines_are_read_only_and_only_public_fields_are_cached(self):
        stamp = iso(self.clock)
        lines = {key:dict(ok=True,state="RUNNING",heartbeatAt=stamp,fails=0) for key in watch._LINES}
        lines.update(sse=dict(ok=False,state="BACKOFF",fakeAlive=True,fails=2,
                              fakeReasons=["heartbeat-stopped","PRIVATE"],lastError="PRIVATE",
                              heartbeatAt=stamp,nextRetryAt=iso(self.clock+60000),pid=987654,url="PRIVATE"),
                     queue=dict(ok=False,state="FATAL",fails=5,backlog=3,outboxDead=2,
                                nextRetryAt=stamp,sourceReadable=False),
                     backup=dict(ok=False,state="HEALING",snapshot="/PRIVATE"),
                     PRIVATE=dict(state="PRIVATE"))
        report = self.put("watchdog",schema="console-watchdog/v1",at=stamp,ok=False,lines=lines,
                          healedThisCycle=["PRIVATE"],collector_heartbeat_at=stamp)
        original = report.read_bytes()
        view = self.sample()
        self.assertIsNone(self.service.source_watch.worker)
        self.assertEqual(find(view,"watchdog")["state"],"warning")
        self.assertIn("共 10 条线路，3 条需核对",find(view,"watchdog")["note"])
        rows = {line["key"]:line for line in view["lines"]}
        self.assertEqual(set(rows),set(watch._LINES))
        self.assertEqual(rows["sse"],dict(key="sse",status="BACKOFF",fails=2,heartbeatAt=self.clock,
                                          nextRetryAt=self.clock+60000,note="心跳停止"))
        self.assertIn("积压 3 条",rows["queue"]["note"])
        self.assertIsNone(rows["queue"]["nextRetryAt"])
        self.assertEqual(rows["backup"]["status"],"HEALING")
        self.assertEqual(rows["collector"]["status"],"ok")
        for secret in ("PRIVATE","987654","lastError","fakeReasons","pid"):
            self.assertNotIn(secret,str((view,self.service.source_watch.cache)))
        self.clock += 301000
        self.assertEqual(find(self.sample(),"watchdog")["state"],"stale")
        self.assertEqual(report.read_bytes(),original)
        self.assertEqual(list(self.root.iterdir()),[report])

    def test_invalid_and_replaced_watchdog_reports_do_not_retain_lines(self):
        stamp = iso(self.clock)
        lines = dict(sse=dict(ok="true",state="RUNNING",heartbeatAt="PRIVATE",fails=-1))
        report = self.put("watchdog",schema="console-watchdog/v1",at=stamp,ok=True,lines=lines)
        line = self.sample()["lines"][0]
        self.assertEqual((line["status"],line["heartbeatAt"],line["fails"]),("unknown",None,None))
        self.root.chmod(0o750)
        self.assertFalse(self.sample()["lines"])
        self.root.chmod(0o700)
        old = report.rename(self.root/"unselected")
        self.assertFalse(self.sample()["lines"])
        report.symlink_to(old)
        self.put("probe",schema="freshness-probe/v1",at=stamp,level="ok",
                 checks=[dict(name="workers",level="ok")])
        view = self.sample()
        self.assertFalse(view["lines"])
        self.assertEqual(find(view,"watchdog")["state"],"invalid")
        self.assertEqual(find(view,"probe")["state"],"current")

    def test_watchdog_does_not_claim_a_healthy_sse_against_its_own_evidence(self):
        stamp=iso(self.clock)
        lines={k:dict(ok=True,state="RUNNING",heartbeatAt=stamp) for k in watch._LINES}
        for field,value,note in (("heartbeatOk",False,"心跳停止"),("heartbeatOk",None,"未确认推送心跳"),
                                 ("healthzOk",False,"健康检查未通过"),("healthzOk","PRIVATE","未确认健康检查"),
                                 ("heartbeatAt",iso(self.clock+10000),"心跳晚于巡检报告")):
            with self.subTest(field=field,value=value):
                report=dict(lines,sse=dict(lines["sse"],**{field:value}))
                self.put("watchdog",schema="console-watchdog/v1",at=stamp,ok=True,lines=report)
                view=self.sample()
                self.assertEqual(find(view,"watchdog")["state"],"warning")
                line=next(r for r in view["lines"] if r["key"]=="sse")
                self.assertEqual((line["status"],line["note"]),("review",note))
                self.assertNotIn("PRIVATE",str(view))

    def test_probe_original_level_and_age_survive_expiry_and_repeated_samples(self):
        stamp = iso(self.clock)
        self.put("probe",schema="freshness-probe/v1",at=stamp,maxAgeSec=120,level="ok",
                 checks=[dict(name="sessions",level="ok",ageSec=90),
                         dict(name="context",level="ok",ageSec=421.5),
                         dict(name="spaceDb.realtime",level="ok",ageSec=610),
                         dict(name="singleWriter",level="ok",ageSec=300)])
        monitor = self.begin()
        self.clock += 30000
        self.assertEqual(find(self.sample(),"probe")["state"],"current")
        self.clock += 30000
        monitor.halt.tick()
        self.assertTrue(monitor.halt.idle.wait(5))
        view = self.sample()
        self.assertEqual(find(view,"probe")["state"],"warning")
        self.assertIn("共 4 项，0 项需核对",find(view,"probe")["note"])
        self.assertIn("1 项已超限",find(view,"probe")["note"])
        self.assertEqual(view["checks"][0],dict(name="会话",level="ok",age=90,limit=120,estimated=150))
        self.assertEqual([c["limit"] for c in view["checks"]],[120,600,900,None])
        self.assertEqual(self.sample()["checks"][1]["estimated"],481.5)
        self.assertNotIn("estimated",monitor.cache["probe"][1]["checks"][0])
        self.clock += 241000
        self.assertEqual(find(self.sample(),"probe")["state"],"stale")

    def test_probe_absent_or_unreliable_clocks_and_non_time_checks(self):
        for stamp in (None,iso(self.clock+10000),iso(self.clock-1000)):
            self.put("probe",schema="freshness-probe/v1",at=stamp,level="warn",maxAgeSec=True,
                     checks=[dict(name="feed",level="ok",ageSec=300),
                             dict(name="context",level="warn",ageSec=-0.1),
                             dict(name="botQuota",level="warn",ageSec=None),
                             dict(name="PRIVATE",level="warn",ageSec=False,detail="PRIVATE")])
            checks = self.sample()["checks"]
            self.assertEqual([c["limit"] for c in checks],[None,600,600,None])
            self.assertTrue(all(c["estimated"] is None for c in checks[1:]))
            self.assertEqual(checks[0]["estimated"],301 if stamp==iso(self.clock-1000) else None)
            self.assertNotIn("PRIVATE",str(checks))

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

    def test_local_detail_is_reduced_before_caching_and_respects_redaction(self):
        stamp = iso(self.clock)
        marker = "PRIVATE"
        path = self.root/marker
        diff = f"--- {path}\n+++ {path}\n@@ -1 +1,2 @@\n-PRIVATE\n+PRIVATE\n+PRIVATE"
        doc = dict(schema="console-realtime-search/v1",generatedAt=stamp,
                   sources=[dict(name="订阅",status="error",lastCheckedAt=stamp,fails=2,
                                 lastError="HTTP Error 429: https://PRIVATE/?q=PRIVATE",url=marker,
                                 nextCheckAt=iso(self.clock+60000)),
                            dict(name="账号 PRIVATE",status="error",lastError=str(path/"HTTP 404"))],
                   events=[dict(source="订阅",kind="page_changed",at=stamp,diff=diff,link=marker),
                           dict(source="订阅",kind="new_entry",at=stamp,diff=diff,title=marker)])
        for redacted in (False,True):
            self.put("search",**doc,**({"redacted":True} if redacted else {}))
            view = self.sample()
            search = view["search"]
            self.assertEqual(search["sources"][0]["cause"],None if redacted else "rate")
            self.assertEqual(search["sources"][0]["nextCheckAt"],self.clock+60000)
            self.assertEqual(search["sources"][1]["cause"],None if redacted else "other")
            self.assertIsNone(search["events"][0]["diffCounts"])
            self.assertEqual(search["events"][1]["diffCounts"],None if redacted else dict(added=2,removed=1))
            self.assertNotIn(marker,str((view,self.service.source_watch.cache,self.service.source_watch.search_samples)))

    def test_known_failure_prefixes_and_recognizable_diff_excerpts_only(self):
        for value,cause in (("HTTP 500","server"),("HTTPError: 403 Forbidden","access"),
                            ("HTTP 404","missing"),("HTTP 400","request"),("timed out","timeout"),
                            ("<urlopen error timed out>","timeout"),("https://x/?q=timeout","other"),
                            (None,None),({},None),("",None)):
            self.assertEqual(watch._cause(value),cause)
        for value in (None,[],123,"x"*4000,"--- old\n+++ new","-old\n+new",
                      "@@ -1 +1 @@\n-a\n-b","@@ -1 +1 @@\n-a\n+"+"b"*4000):
            self.assertIsNone(watch._diff_counts(value))
        excerpt = "@@ -1,2 +1,2 @@\n shared\n-a\n+b\n@@ -7,3 +7 @@\n-c"
        self.assertEqual(watch._diff_counts(excerpt.ljust(4000)),dict(added=1,removed=2))

    def search_snapshot(self, *sources, **options):
        rows = [dict(dict(name="公开更新",status="ok",type="feed",fails=0,
                          lastCheckedAt=iso(self.clock)), **s) for s in sources]
        self.put("search",schema="console-realtime-search/v1",redacted=True,generatedAt=iso(self.clock),
                 sources=rows,events=[],**options)

    def test_public_repeated_samples_compare_checks_not_polls_including_background(self):
        first = self.clock
        self.search_snapshot(dict(items=3))
        monitor = self.begin()
        self.assertNotIn("previous",self.sample()["search"]["sources"][0])
        self.clock += 30_000
        self.search_snapshot(dict(items=5,status="error",fails=1))
        monitor.halt.tick()
        self.assertTrue(monitor.halt.idle.wait(5))
        expected = dict(at=first,status="ok",items=3,fails=0)
        for _ in range(2):
            row = self.sample()["search"]["sources"][0]
            self.assertEqual(row["previous"],expected)
            self.assertIsNone(row["cause"])
        self.clock += 30_000
        self.search_snapshot(dict(items=5,status="error",fails=1,lastCheckedAt=iso(first+30000)))
        self.assertEqual(self.sample()["search"]["sources"][0]["previous"],expected)
        self.clock += 30_000
        self.search_snapshot(dict(items=4))
        self.assertEqual(self.sample()["search"]["sources"][0]["previous"],
                         dict(at=first+30000,status="error",items=5,fails=1))

    def test_no_comparison_for_unreliable_or_ambiguous_sources(self):
        for sources,options in (([{},{}],{}),([dict(type="page")],{}),([dict(name="监控源1")],{}),
                                ([dict(name=str(self.root/"PRIVATE"))],{}),([dict(stale=True)],{}),
                                ([dict(status="error",stale=True)],{}),([dict(status="never")],{}),
                                ([{}],dict(stale=True)),([{}],dict(refreshFailed=True))):
            self.clock += 30_000
            self.search_snapshot(dict(items=3))
            self.sample()
            self.clock += 30_000
            self.search_snapshot(*sources,**options)
            self.assertNotIn("previous",self.sample()["search"]["sources"][0])
            self.clock += 30_000
            self.search_snapshot(dict(items=5))
            self.assertNotIn("previous",self.sample()["search"]["sources"][0])
        self.clock += 30_000
        with TemporaryDirectory() as other:
            self.host.workbench.legacy_source = Path(other)
            self.sample()
        self.host.workbench.legacy_source = self.root
        self.search_snapshot(dict(items=9))
        self.assertNotIn("previous",self.sample()["search"]["sources"][0])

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
