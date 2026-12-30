"""Grant and journal invariants for a per-member engine. No inference in these tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue, dialogue_store as store, member_preferences as prefs, personal_space
from .roster import bot_id


class Routing(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.path, create=True)
        self.s = dialogue.Dialogue(self.host)
        self.addCleanup(self.s.close)
        self.s.start()
        # Journal-only data. There is no verified engine root or worker here.
        self.s.available = self.s.model = prefs._CHAT
        self.s.alternate = prefs._CODE
        self.s.limit = self.s.ceiling = 3
        self.a, self.b = bot_id("muse"), bot_id("hubu")

    def update(self, **change):
        view = self.s.handle("preferences", dict(actor=self.a))
        body = dict(actor=self.a, requestId=str(uuid4()), change=change, version=view["stamp"])
        return self.s.handle("preferences",body)

    def route(self, text):
        return self.update(field="modelRoute", text=text)

    def request(self):
        return dict(requestId=str(uuid4()),room=str(uuid4()),kind="group",title="读书会",
                    people=[self.a,self.b],revision=0,mode="named",text="分工",to=[self.a,self.b],
                    quote=None,connection=self.s.revision)

    def reserve(self, body, verify=None):
        with self.s.check()._db(write=True) as db:
            return store.append(db, body, self.s.profiles(), self.s._usage(db), dialogue.describe, check_models=verify)

    def usage(self):
        return self.s.handle("",None)["usage"]

    def test_no_silent_reroute_or_partial_grant(self):
        stale = self.request()
        self.assertIsNone(self.route("code")["selected"])
        with self.assertRaisesRegex(store.Conflict, "已有变化"):
            self.reserve(stale)
        with self.assertRaisesRegex(store.Conflict, "未启用"):
            self.reserve(self.request())
        self.assertEqual(self.usage()["reserved"],0)
        self.assertFalse(self.s.handle("",None)["rooms"])
        self.assertIsNone(self.s.thread)
        self.assertTrue(self.route("code-first")["backupUsed"])
        self.assertEqual(self.usage()["routes"][self.a]["model"],prefs._CHAT)
        def unavailable(names):
            self.assertEqual(names,{prefs._CHAT})
            raise store.Conflict("引擎不可用")
        with self.assertRaisesRegex(store.Conflict, "引擎不可用"):
            self.reserve(self.request(),unavailable)
        self.assertFalse(self.usage()["reserved"])

    def test_frozen_per_job_in_a_single_mixed_order(self):
        self.s.allowed_alternate = self.s.alternate
        self.assertEqual(self.route("code-first")["selected"],prefs._CODE)
        body = self.request()
        checked=[]
        self.assertTrue(self.reserve(body,checked.append))
        self.assertEqual(checked,[{prefs._CHAT,prefs._CODE}])
        self.route("auto")
        self.assertFalse(self.reserve(body,self.fail))
        self.assertEqual(self.usage()["reserved"],2)
        with self.s.check()._db() as db:
            self.assertEqual(db.execute("SELECT actor,model FROM dialogue_work ORDER BY job").fetchall(),
                             [(self.a,prefs._CODE),(self.b,prefs._CHAT)])
        self.assertTrue(self.s._take()[3]["_alternate"])
        self.assertNotIn("_alternate",self.s._take()[3])
        self.assertEqual(self.usage()["used"],2)

    def test_interruption_drops_both_grants_preserving_charge(self):
        self.s.allowed_alternate = self.s.alternate
        self.route("code")
        request = self.request()
        self.reserve(request)
        self.s._take()
        marker = self.path/"desk"/"DELIBERATIONS_REVOKED"
        marker.touch()
        with self.assertRaises(Refusal):
            self.usage()
        marker.unlink()
        u = self.usage()
        self.assertNotEqual(request["connection"],u["revision"])
        self.assertFalse(u["dual"])
        self.assertIsNone(u["model"])
        self.assertEqual(tuple(u[k] for k in ("used","unknown","reserved","remaining","ceiling")),(1,1,0,0,3))
        with self.assertRaisesRegex(store.Conflict, "尚未连接"):
            self.reserve(self.request())
        with self.s.check()._db() as db:
            self.assertEqual(db.execute("SELECT action, used, reserved FROM member_audit_log").fetchall(),
                             [("interrupted",1,0)])

    def test_invalid_and_uninstalled_choices_cannot_be_restored(self):
        self.route("chat-first")
        self.route("auto")
        self.s.alternate = None
        for value in ("chat-first","code","external",[],None):
            with self.assertRaises(store.Conflict):
                self.route(value)
        with self.assertRaisesRegex(store.Conflict,"先配置"):
            self.update(restore=1)
        self.assertEqual(self.s.handle("preferences",dict(actor=self.a))["revision"],2)
        self.assertNotIn("routes",self.usage())
        self.s.alternate = prefs._CODE
        self.assertFalse(self.update(restore=1)["backupUsed"])
        self.assertNotEqual(self.s.revision,None)

    def test_no_implicit_grant(self):
        for value in ("unknown",None,prefs._CHAT,""):
            with self.assertRaises(store.Conflict):
                self.s.handle("connection",dict(model=prefs._CHAT,limit=0,revision=self.s.revision,alternate=value))
        self.assertEqual(self.s.model,prefs._CHAT)
        self.assertIsNone(self.s.allowed_alternate)
