"""Owner partition and actual sleeper, no external scheduling, model or network."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase
from uuid import uuid4

from . import dialogue, dialogue_store as store, member_routines as routines, personal_space
from .project_routes import dispatch
from .roster import bot_id, LEAD
from .routes import PREFIX

_INTERVAL = dict(type="interval",hours=2)


class MemberRoutines(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.actor,self.other = bot_id("muse"),bot_id("hubu")
        self.open(True)

    def open(self, create=False):
        self.host = personal_space.open_space(self.home,create=create)
        self.enterContext(dialogue.opened(self.host))
        self.service = self.host.dialogue

    def call(self, body, want=200, suffix="/routines"):
        status, payload, _ = dispatch(self.host, PREFIX+"/dialogue"+suffix, body)
        self.assertEqual(status,want,payload)
        return payload

    def request(self, action, kind="todos", actor=None, **fields):
        actor = actor or self.actor
        stamp = self.call(dict(actor=actor))["items"][kind]["stamp"]
        return dict(action=action,kind=kind,actor=actor,stamp=stamp,requestId=str(uuid4()),**fields)

    def change(self, action, kind="todos", **fields):
        return self.call(self.request(action,kind,**fields))["items"][kind]

    def set_deadline(self, due):
        # Seed an actual pending slot close to now, without a test clock or a special API.
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE member_routines SET due=?",(due,))

    def wait_result(self, size):
        end = monotonic()+6
        while monotonic()<end:
            with self.host.deliberations._db() as db:
                count = db.execute("SELECT count(*) FROM member_routine_runs").fetchone()[0]
            if count==size:
                return self.call(dict(actor=self.actor))["items"]["todos"]
            sleep(.03)
        self.fail("expected timer did not commit")

    def test_overview_has_only_configured_summaries(self):
        self.assertEqual(self.call({"op":"overview"})["rows"], [])
        self.change("save",schedule=_INTERVAL)
        rows=self.call({"op":"overview"})["rows"]
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["actor"],rows[0]["kind"],rows[0]["next"]),(self.actor,"todos",None))
        self.assertEqual(rows[0]["schedule"],_INTERVAL)
        self.assertIsNone(rows[0]["last"])
        self.change("run")
        last=self.call({"op":"overview"})["rows"][0]["last"]
        self.assertEqual(set(last),{"at","due","total"})
        self.call({"op":"overview","actor":self.actor},want=409)

    def test_time_and_lifecycle(self):
        def ms(value):
            return int(datetime.fromisoformat(value+"+08:00").timestamp()*1000)
        at = ms("2026-12-28T09:00")
        self.assertEqual(routines._first(dict(type="daily",time="09:00"),at),ms("2026-12-29T09:00"))
        self.assertEqual(routines._first(dict(type="weekly",day=1,time="09:00"),at),ms("2027-01-04T09:00"))
        self.assertEqual(routines._first(dict(type="weekly",day=5,time="09:00"),at),ms("2027-01-01T09:00"))
        self.assertIsNone(self.service.routines.worker)
        self.assertIsNone(self.change("save",schedule=_INTERVAL)["next"])
        self.assertIsNone(self.service.routines.worker)
        self.assertGreater(self.change("enable")["next"],store.now())
        worker = self.service.routines.worker
        self.assertTrue(worker.is_alive())
        deadline = store.now()+250
        self.set_deadline(deadline)
        self.service.routines.wake.set()
        first = self.wait_result(1)
        self.assertGreaterEqual(first["history"][0]["at"],deadline)
        self.assertEqual(first["history"][0]["due"],deadline)
        self.assertEqual(first["next"],deadline+2*routines._HOUR)
        self.service.close()
        self.assertFalse(worker.is_alive())
        late = store.now()-5*routines._HOUR
        self.set_deadline(late)
        self.open()
        catchup = self.wait_result(2)
        self.assertEqual(catchup["history"][0]["skipped"],2)
        self.assertEqual(catchup["next"],late+6*routines._HOUR)
        self.service.close()
        self.open()
        self.assertEqual(self.call(dict(actor=self.actor))["items"]["todos"],catchup)
        worker = self.service.routines.worker
        self.assertIsNone(self.change("pause")["next"])
        worker.join(3)
        self.assertFalse(worker.is_alive())

    def test_owner_reports_only_current_assignments(self):
        room = str(uuid4())
        req = dict(requestId=str(uuid4()),room=room,kind="group",title="筹备会",people=[self.actor,self.other],
                   revision=0,mode="note",text="不读这条私密笔记",to=None,quote=None)
        self.call(req,suffix="")
        def board(n, **change):
            key = str(uuid4())
            self.call(dict(room=room,revision=1,boardVersion=n,requestId=key,change=change),suffix="/board")
            return key
        one = board(0,type="todo",person=self.actor,text="旧内容",source=None)
        board(1,type="edit",key=one,person=self.other,text="别人的事项")
        two = board(2,type="todo",person=self.actor,text="已结事项",source=None)
        board(3,type="done",key=two,done=True)
        board(4,type="todo",person=self.actor,text="核对物料",source=None)
        board(5,type="memory",text="内部约定")
        for kind in ("todos","lead","review"):
            self.change("save",kind,schedule=_INTERVAL)
        result = self.change("run")["history"][0]
        self.assertEqual(result["lines"],["筹备会　核对物料"])
        self.assertIsNone(result["due"])
        self.assertIn("未结待办 2 项",self.change("run","lead")["history"][0]["lines"][0])
        board(6,type="lead",person=self.other)
        self.assertEqual(self.change("run","lead")["history"][0]["total"],0)
        self.assertEqual(self.change("run","review")["history"][0]["total"],0)
        self.assertFalse(self.call(dict(actor=self.other))["items"]["todos"]["history"])
        # Journal-only reservation fixture. No inference, response or synthetic usage.
        with self.host.deliberations._db(write=True) as db:
            budget = dict(store.usage(db,"reservation-only",2),revision=self.service.revision)
            store.append(db,dict(req,mode="each",requestId=str(uuid4()),revision=1,lead=self.other,
                         connection=self.service.revision),self.service.profiles(),budget,dialogue.describe)
            db.execute("UPDATE dialogue_work SET status='running' WHERE actor=?",(self.actor,))
            store.interrupt(db)
        self.assertEqual(self.change("run","review")["history"][0]["lines"],["筹备会　第 2 轮 · 结果待核"])
        self.assertNotIn("私密笔记",str(self.call(dict(actor=self.actor))))
        page = self.call(dict(op="list",room=room),suffix="/incidents")
        self.assertEqual(self.preview(),[])
        pending, = self.preview(self.other)
        self.assertIn("未确认中断 2 条",pending["line"])
        self.assertEqual(pending["link"]["interrupted"],2)
        for event in page["rows"]:
            self.call(dict(op="settle",job=event["job"],proof=event["proof"],session=page["session"],
                           room=room,decision="no_retry"),suffix="/incidents")
        self.assertIn("未确认中断 0 条",self.preview(self.other)[0]["line"])
        self.assertIsNone(self.preview(self.other)[0]["link"]["interrupted"])
        review = self.change("run","review")["history"]
        self.assertEqual(review[0]["total"],0)
        self.assertEqual(review[1]["total"],1)

    def preview(self, actor=None):
        result = self.call(dict(actor=actor or self.actor,preview="lead"))
        self.assertIs(result["actionAllowed"],False)
        return result["items"]["lead"]["current"]

    def test_lead_snapshot_tracks_owner_decisions_and_last_trustworthy_measurement(self):
        self.service.start()
        room = str(uuid4())
        def add(n,window):
            key = str(uuid4())
            req = dict(requestId=key,room=room,kind="group",title="展会",people=[self.actor,self.other],
                       revision=n,mode="ask",text="提问原文",to=self.other,quote=None,connection=self.service.revision)
            with self.host.deliberations._db(write=True) as db:
                store.append(db,req,self.service.profiles(),
                             dict(model="fixture",remaining=2,revision=self.service.revision),dialogue.describe)
                result = dict(text="回复原文",prompt=3000,completion=72,contextMeter=dict(window=window))
                db.execute("UPDATE dialogue_work SET status='answered',finished=?,result=? WHERE turn=?",
                           (store.now(),store.encode(result),key))
            return key
        turn = add(0,4096)
        mark = dict(room=room,turn=turn,actor=self.other,version=0,rating="check",saved=False)
        self.call(mark,suffix="/marks")
        row, = self.preview()
        self.assertIn("待核对回复 1 条",row["line"])
        self.assertIn("75%（3072 / 4096 词元），达到 75% 提醒线。待我定压缩",row["line"])
        self.assertEqual(row["link"],dict(room=room,marked=1,interrupted=None,meter=1))
        self.assertNotIn("原文",str(row))
        self.assertEqual(self.preview(self.other),[])
        self.change("save","lead",schedule=_INTERVAL)
        first = self.change("run","lead")["history"][0]
        self.assertEqual(first["lines"],[row["line"]])
        self.assertEqual(first["links"],[row["link"]])
        detail = self.call(dict(op="detail",room=room),suffix="/context")
        self.assertTrue(detail["row"]["pending"])
        self.assertFalse(detail["events"])
        self.call(dict(op="reject",room=room,job=detail["row"]["reading"]["job"],session=detail["session"],
                       n=0,revision=1),suffix="/context")
        self.call(dict(mark,rating="useful",version=1),suffix="/marks")
        after, = self.preview()
        self.assertNotIn("待我定压缩",after["line"])
        self.assertIn("待核对回复 0 条",after["line"])
        self.assertIsNone(after["link"]["marked"])
        add(1,None)
        partial, = self.preview()
        self.assertIn("当前水位未知",partial["line"])
        self.assertNotIn("待我定压缩",partial["line"])
        self.assertEqual(partial["link"]["meter"],1)
        self.call(dict(room=room,revision=2,labelVersion=0,alias="",pinned=False,archived=True),suffix="/organize")
        self.assertEqual(self.preview(),[])
        history = self.change("run","lead")["history"]
        self.assertEqual(history[0]["total"],0)
        self.assertEqual(history[1],first)

    def test_lead_groups_batched_read_only_and_bounded_history(self):
        self.service.start()
        with self.host.deliberations._db(write=True) as db:
            profiles = self.service.profiles()
            for i in range(12):
                req = dict(requestId=str(uuid4()),room=str(uuid4()),kind="swarm",title="议题 "+str(i),
                           people=[self.actor,self.other],revision=0,mode="note",planOnly=True,
                           text="内部材料",to=None,quote=None)
                store.append(db,req,profiles,{},dialogue.describe)
            commands = []
            db.set_trace_callback(commands.append)
            rows = routines._lead(db,self.actor)
            db.set_trace_callback(None)
            self.assertLessEqual(len(commands),6)
            self.assertFalse(routines._exists(db))
        self.assertEqual(len(rows),12)
        self.assertEqual(rows,self.preview())
        self.assertIn("蜂群",rows[0]["line"])
        self.assertIn("水位未知",rows[0]["line"])
        self.assertNotIn("内部材料",str(rows))
        self.change("save","lead",schedule=_INTERVAL)
        run = self.change("run","lead")["history"][0]
        self.assertEqual((run["total"],len(run["lines"]),len(run["links"])),(12,10,10))

    def test_shape_stale_replay_and_concurrency(self):
        for rule in (dict(type="interval",hours=True),dict(type="daily",time="24:00"),
                     dict(type="weekly",time="00:00",day=0),dict(type="script",text="x"),dict(_INTERVAL,model=True)):
            self.call(self.request("save",schedule=rule),409)
        self.call(dict(actor=LEAD),403)
        self.call(dict(actor=self.actor,workspace="other"),409)
        save = self.request("save",schedule=_INTERVAL)
        self.call(dict(save,actor=self.other),409)
        view = self.call(save)
        self.assertEqual(self.call(save),view)
        self.call(dict(save,kind="lead"),409)
        run = self.request("run")
        with ThreadPoolExecutor(2) as pool:
            one,two = pool.map(self.call,[run,run])
        self.assertEqual(one,two)
        self.assertEqual(len(one["items"]["todos"]["history"]),1)
        self.call(dict(run,requestId=str(uuid4())),409)
        result = self.change("enable")
        self.assertEqual(self.change("run")["next"],result["next"])
        self.assertIsNone(self.change("pause")["next"])
        for _ in range(10):
            last = self.change("run")
        self.assertEqual(len(last["history"]),10)
        self.assertEqual(self.call(None,suffix="")["usage"]["used"],0)
        self.assertFalse(self.host.workbench.list_goals())

    def test_revoke_before_deadline_and_space_boundary(self):
        req = self.request("save",schedule=_INTERVAL)
        self.call(req)
        self.change("enable")
        worker = self.service.routines.worker
        marker = self.home/"desk"/"DELIBERATIONS_REVOKED"
        with self.assertLogs(level="WARNING"):
            with self.service.lock:
                self.set_deadline(store.now()-1)
                marker.touch()
                self.service.routines.wake.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.call(dict(actor=self.actor),403)
        self.service.close()
        marker.rename(marker.with_suffix(".inactive"))
        with self.host.deliberations._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM member_routine_runs").fetchone()[0],0)
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.open(True)
        self.call(req,409)
        self.assertIsNone(self.call(dict(actor=self.actor))["items"]["todos"]["schedule"])
        self.assertIsNone(self.service.routines.worker)

    def test_paused_and_revoked(self):
        self.change("save",schedule=_INTERVAL)
        self.change("enable")
        registry = self.host.ports["C"].target.registry(self.host.scope["org_id"])
        registry.pause_member(self.actor)
        self.call(self.request("run"),409)
        self.assertFalse(self.call(dict(actor=self.actor))["active"])
        worker = self.service.routines.worker
        self.set_deadline(store.now()-1)
        self.service.routines.wake.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        item = self.call(dict(actor=self.actor))["items"]["todos"]
        self.assertIsNone(item["next"])
        self.assertEqual(item["history"],[])
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(dict(actor=self.actor),403)
