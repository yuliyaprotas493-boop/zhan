"""Isolated, real reservations and interruptions. No engine or simulated answer."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue, dialogue_incidents as incidents, dialogue_store as store, personal_space
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX

PRIVATE = "此处不是可展示的历史对话"


def reserve(service, mode="brief", title="售后讨论"):
    people=[bot_id("muse"),bot_id("hubu")]
    req=dict(room=str(uuid4()), requestId=str(uuid4()), people=people, title=title, kind="swarm" if mode=="brief" else "group",
             mode=mode, text=PRIVATE, revision=0, connection=service.revision, to=None, quote=None)
    profiles=service.profiles()
    with service.check()._db(write=True) as db:
        store.append(db,req,profiles,dict(model="reservation-only",revision=service.revision,remaining=2),dialogue.describe)
    return req


class ReplyIncidents(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.open(True)

    def open(self,create=False):
        self.host=personal_space.open_space(self.home,create=create)
        self.enterContext(dialogue.opened(self.host))
        self.service=self.host.dialogue
        self.service.start()

    def stop(self,mode="brief"):
        req=reserve(self.service,mode)
        self.assertTrue(self.service._take())
        self.service.handle("stop",{"requestId":req["requestId"]})
        return req

    def page(self,**query):
        return incidents.handle(self.service,dict(op="list",**query))

    def count(self):
        with self.service.check()._db() as db:
            return incidents.count_pending(db)

    def request(self,page,i=0):
        r=page["rows"][i]
        return dict(op="settle",room=r["room"],job=r["job"],proof=r["proof"],session=page["session"],
                    decision="checked" if r["state"]=="unknown" else "stopped")

    def snapshot(self):
        with self.service.check()._db() as db:
            return (store.usage(db,None,2),list(db.execute("SELECT * FROM dialogue_work")),
                    list(db.execute("SELECT * FROM dialogue_unread")),list(db.execute("SELECT * FROM dialogue_turns")))

    def test_job_facts_and_restart(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertEqual(incidents.count_pending(db),0)
        req=reserve(self.service)
        self.assertEqual(self.count(),0)
        self.service._take()
        self.assertFalse(self.page()["rows"])
        self.service.handle("stop",dict(requestId=req["requestId"]))
        snapshot=self.snapshot()
        self.assertEqual(snapshot[0]["used"],1)
        room=req["room"]
        page=self.page(room=room)
        self.assertEqual(self.count(),2)
        self.assertNotIn(PRIVATE,str(page))
        self.assertEqual([(r["actor"],r["lead"],r["state"]) for r in page["rows"]],
                         [(bot_id("muse"),True,"cancelled"),(bot_id("hubu"),False,"unknown")])
        self.assertEqual(self.page(actor=bot_id("hubu"))["pending"],1)
        self.assertIsNone(page["scope"]["meter"])
        self.assertTrue(page["scope"]["reason"])
        first=self.request(page)
        with patch.object(self.service,"changed") as changed:
            incidents.handle(self.service,first)
            changed.assert_called_once()
        with self.assertRaises(store.Conflict):
            incidents.handle(self.service,first)
        self.assertEqual(self.count(),1)
        self.service.close()
        self.open()
        with self.assertRaises(store.Conflict):
            incidents.handle(self.service,self.request(page,1))
        self.assertEqual(self.count(),1)
        incidents.handle(self.service,self.request(self.page()))
        self.assertEqual(self.count(),0)
        self.assertEqual([r["decision"] for r in self.page(history=True)["rows"]],["checked","stopped"])
        self.assertEqual(snapshot,self.snapshot())

    def test_original_lead_and_conflicts(self):
        req=self.stop("relay")
        page=self.page()
        old=self.request(page)
        room=req["room"]
        def change(n,**data):
            self.service.handle("board",dict(room=room,boardVersion=n,revision=1,requestId=str(uuid4()),change=data))
        change(0,type="lead",person=bot_id("hubu"))
        change(1,type="todo",person=bot_id("hubu"),text=PRIVATE,source=None)
        current=self.page(room=room)
        self.assertEqual(current["scope"]["lead"],bot_id("hubu"))
        self.assertEqual((current["scope"]["tasks"],current["scope"]["assigned"]),(1,1))
        self.assertTrue(current["rows"][1]["lead"])
        self.assertEqual(current["rows"][1]["actor"],bot_id("muse"))
        self.assertNotIn(PRIVATE,str(current))
        good=self.request(current)
        for bad in (old,dict(good,job=True),dict(good,room=str(uuid4())),dict(good,decision="checked"),
                    dict(good,proof="a"*64),dict(good,job=current["rows"][1]["job"]),dict(good,session=str(uuid4())),
                    dict(good,decision="retry"),dict(good,note="任意文字")):
            with self.assertRaises(store.Conflict):
                incidents.handle(self.service,bad)
        self.assertEqual(self.count(),2)
        with patch.object(self.host,"personal_space",False),self.assertRaises(Refusal):
            incidents.handle(self.service,good)
        original=self.service.check
        with patch.object(self.service,"check",side_effect=[original(),Refusal("DISCUSSION_GRANT_REVOKED")]), self.assertRaises(Refusal):
            incidents.handle(self.service,good)
        self.assertEqual(self.count(),2)

    def test_paging_and_double_confirmation(self):
        self.stop()
        with patch.object(incidents,"_PAGE",1):
            first=self.page()
            second=self.page(before=first["next"])
            self.assertIsNone(second["next"])
            self.assertNotEqual(first["rows"][0]["job"],second["rows"][0]["job"])
            cmd=dict(self.request(first),decision="no_retry")
            def settle(_):
                try:
                    incidents.handle(self.service,cmd)
                    return 1
                except store.Conflict:
                    return 0
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sum(pool.map(settle,range(2))),1)
            incidents.handle(self.service,self.request(second))
            history=self.page(history=True)
            last=self.page(history=True,before=history["next"])
            self.assertEqual(last["rows"][0]["decision"],"no_retry")
            self.assertIsNone(last["next"])
            self.assertEqual(self.count(),0)

    def test_personal_route(self):
        self.stop()
        def call(body,expected=200):
            status,data,kind=dispatch(self.host,PREFIX+"/dialogue/incidents",body)
            self.assertEqual((status,kind),(expected,"json"))
            return data
        def home_count():
            status,data,kind=dispatch(self.host,PREFIX+"/dialogue/attention",None)
            self.assertEqual((status,kind),(200,"json"))
            return data["incidents"]
        self.assertEqual(home_count(),2)
        stale=self.request(call({"op":"list"}))
        self.service.interrupted.set()
        call(stale,409)
        data=call({"op":"list"})
        self.assertIs(data["actionAllowed"],False)
        command=self.request(data)
        call(command)
        call(command,409)
        self.assertEqual(self.count(),1)
        self.assertEqual(home_count(),1)
