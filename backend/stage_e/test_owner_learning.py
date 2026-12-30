"""Synthetic protocol/denial checks only. Model decisions are tested in the evolve browser case."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

from batch2_protocol import digest
from . import owner_learning as study, owner_goals as goals, owner_methods as methods
from .dialogue_store import Conflict
from .offline_assets import FINGERPRINT
from .roster import bot_id


class GuardTests(TestCase):
    def setUp(self):
        self.key=str(uuid4())
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        profiles={bot_id(name):dict(name=name,purpose=name,status="candidate")
                  for name in ("hubu","zhongshu-1","libu-li2","xingbu","menxia")}
        self.profiles=profiles
        self.service=SimpleNamespace(profiles=lambda: profiles,root="local",available="B",fingerprint=FINGERPRINT)

    def record(self,seat="hu.1"):
        return dict(team=methods.participants(self.service,seat),
                    contract=dict(steps=[dict(seat=seat)]),models={"author":"A"},id=self.key,request="fixture")

    def test_owner_cannot_choose_reviewer_limit_or_force_conclusion(self):
        body=dict(op="learn",requestId=self.key,seal="0"*64,maxCalls=1)
        goals._validate(body)
        for edits in (dict(maxCalls=0),dict(maxCalls=2),dict(maxCalls=True),dict(reviewer="hubu"),
                      dict(approve=True),dict(model="user"),dict(command="test"),dict(seal="x")):
            with self.subTest(edits=edits),self.assertRaises(Conflict):
                goals._validate(dict(body,**edits))

    def test_reviewer_mapping_and_no_substitution(self):
        for seat in ("hu.1","zhongshu.1","li_ritual.1","xing.1"):
            r=self.record(seat)
            a=study.assignment(self.service,r)
            self.assertEqual(a["role"],"menxia" if seat=="xing.1" else "xingbu")
            self.assertNotEqual(a["author"],a["reviewer"])
            reviewer=self.profiles[a["reviewer"]]
            reviewer["status"]="paused"
            with self.assertRaises(Conflict):
                study.assignment(self.service,r)
            reviewer["status"]="candidate"
            self.profiles[a["author"]]["purpose"]+="（已变动）"
            with self.assertRaises(Conflict):
                study.assignment(self.service,r)
        self.service.available="A"
        with self.assertRaises(Conflict):
            study.assignment(self.service,self.record())

    def test_doubled_requests_recovery_and_explicit_retry(self):
        db=self.db
        self.assertFalse(study.pending(db))
        seq=study._reserve(db,self.key,{"limit":1},None)
        with self.assertRaises(Conflict):
            study._reserve(db,self.key,{"limit":1},None)
        self.assertTrue(study.pending(db))
        study.recover(db)
        study.recover(db)
        first=study._latest(db,self.key)
        self.assertEqual(first[2],"interrupted")
        self.assertFalse(study.pending(db))
        with self.assertRaises(Conflict):
            study._store(db,self.key,seq,"applied",{})
        second=study._reserve(db,self.key,{"limit":1},first)
        self.assertGreater(second,seq)
        self.assertEqual(db.execute("SELECT count(*) FROM owner_method_reviews").fetchone()[0],2)
        study._store(db,self.key,second,"rejected",{})
        with self.assertRaises(Conflict):
            study._reserve(db,self.key,{},study._latest(db,self.key))

    def test_damaged_reservation_cannot_be_recovered_or_replayed(self):
        study._reserve(self.db,self.key,{"limit":1},None)
        self.db.execute("UPDATE owner_method_reviews SET state='applied'")
        with self.assertRaises(Conflict):
            study._latest(self.db,self.key)
        with self.assertRaises(Conflict):
            study._reserve(self.db,self.key,{"limit":1},None)

    def test_old_grant_cannot_retry_or_change_member(self):
        record=self.record()
        assigned=study.assignment(self.service,record)
        orders=SimpleNamespace(session="fixture")
        method={"seal":"fixture"}
        first=study.grant(orders,record,method,None,assigned)
        self.assertNotEqual(first,study.grant(orders,record,method,(9,),assigned))
        self.assertNotEqual(first,study.grant(orders,record,method,None,dict(assigned,duty="changed")))
        orders.session="new"
        self.assertNotEqual(first,study.grant(orders,record,method,None,assigned))

    def test_unsubstantiated_approval_or_unverifiable_meter_never_suffices(self):
        req={"context":4096,"tokens":192}
        fixture=dict(raw=json.dumps(dict(decision="pass",quote="原件没有这句话",reason="单元测试数据")),
                     engine="fixture",request=digest(req),elapsedMs=10,
                     counts=dict(prompt=200,completion=20,total=220))
        for edits in ({},dict(engine="other"),dict(raw="{}"),dict(request="unknown"),dict(counts=dict(
                prompt=200,completion=20,total=230))):
            with self.subTest(edits=edits),self.assertRaises(Conflict):
                study._verdict(dict(fixture,**edits),req,"测试原稿",{"engine":"fixture"})

    def test_original_tool_rejection_has_reason_and_no_memory(self):
        doc=dict(trigger="task_done",author="hubu",fact="测试资料",lesson="逐行列出",target="待指定",
                 evidence=["source.json"],scope="仅核算时",expiry="撤回即停",source="单元测试")
        docs={"candidate.json":doc,"source.json":{"test":True}}
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,data in docs.items():
                (root/name).write_text(json.dumps(data))
            subprocess.run([sys.executable,"-IB",str(study._TOOL),"--store",str(root/"pending"),
                            "--repo-root",tmp,"propose","--json-file","candidate.json"],
                           cwd=root,check=True,stdout=subprocess.DEVNULL)
            proposal=json.loads((root/"pending"/"candidates.jsonl").read_text())
            assigned=study.assignment(self.service,self.record())
            verdict=dict(decision="reject",reason="测试原件并未分行。")
            result=study._apply(root,proposal,docs,assigned,verdict)
            self.assertEqual(set(result),{"review"})
            self.assertEqual(result["review"]["decision"],"reject")
            self.assertEqual(result["review"]["reason"],verdict["reason"])
            with self.assertRaises(Conflict):
                study._apply(root,proposal,docs,dict(assigned,role="hubu",reviewer=bot_id("hubu")),verdict)

    def test_missing_receipt_invalidates_automatic_but_not_manual_default(self):
        db=self.db
        db.execute("CREATE TABLE owner_goal_team (id TEXT PRIMARY KEY,withdrawn INTEGER)")
        db.execute("CREATE TABLE owner_goal_runs (id TEXT PRIMARY KEY,state TEXT,accepted INTEGER)")
        db.execute("INSERT INTO owner_goal_team VALUES(?,NULL)",(self.key,))
        db.execute("INSERT INTO owner_goal_runs VALUES(?,'accepted',1)",(self.key,))
        method=dict(source=self.key,kind="budget",withdrawn=None,author="a",seal="fixture",preferred=False)
        methods.choose(db,method,"prefer",methods.choice_seal(method,(0,None)),1,evidence="missing")
        record=dict(id=self.key)
        with self.assertRaises(Conflict):
            study.verify_default(db,None,record,None,method)
        selected=methods.selection(db,"budget")
        methods.reset(db,"fixture","budget",self.key,methods.reset_seal("fixture","budget",selected),2)
        self.assertEqual(methods.selection(db,"budget"),(2,None))
        methods.choose(db,method,"prefer",methods.choice_seal(method,(2,None)),3)
        study.verify_default(db,None,record,None,method)
