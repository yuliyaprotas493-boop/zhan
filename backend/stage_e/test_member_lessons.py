"""Private owner partitions with local journal fixtures. No model or dispatch."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue, dialogue_store as store, member_lessons as lessons, member_preferences, personal_space
from .roster import bot_id


def key():
    return str(uuid4())


class Lessons(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.enterContext(dialogue.opened(self.host))
        self.service = self.host.dialogue
        self.service.start()
        self.book = self.host.deliberations
        self.actor,self.other = bot_id("muse"),bot_id("hubu")
        self.people = self.service.profiles()
        self.room,self.turn = key(),key()
        self.body = dict(room=self.room,kind="group",title="交换会",people=[self.actor,self.other],
                         requestId=self.turn,revision=0,mode="ask",to=self.actor,quote=None,
                         connection=self.service.revision,text="预算300元，怎么分配？")
        self.ref = dict(room=self.room,turn=self.turn,actor=self.actor)
        self.answer = "先问清到场人数，再定量采购。"
        with self.book._db(write=True) as db:
            self.append(db,self.body)
            db.execute("UPDATE dialogue_work SET status='answered',result=?,finished=? WHERE turn=?",
                       (store.encode(dict(text=self.answer)),store.now()-100,self.turn))
        self.mark("useful",0)

    def append(self,db,body):
        budget = dict(store.usage(db,"local-journal-fixture",5),revision=self.service.revision)
        store.append(db,body,self.people,budget,dialogue.describe)

    def mark(self,rating,version):
        return self.service.handle("marks",dict(self.ref,rating=rating,saved=False,version=version))

    def record(self,**change):
        self.note = self.book.record(self.note["id"],dict(requestId=key(),expectedRevision=self.note["revision"],**change))

    def observe(self,impact="confirmed"):
        self.note = self.book.record("",dict(text="怎样安排采购？",requestId=key()))
        self.record(kind="option",option="按人数采购")
        self.record(kind="choose",option="按人数采购")
        self.record(kind="outcome",impact=impact,text="按报名人数采购，结余20元。")

    def load(self,**query):
        return lessons.handle(self.service,dict(self.ref,**query))

    def request(self,kind,**extra):
        return dict(self.ref,requestId=key(),version=self.load()["item"]["seal"],change=dict(kind=kind,**extra))

    def confirm(self):
        self.observe()
        source, = self.load(options=True)["options"]
        return self.request("confirmed",source={k:source[k] for k in ("topic","head","revision")},
                            method="按实际报名人数采购")

    def test_owner_reserve_survives_recalculation_and_blocks_learning(self):
        question = "物料预算300元，怎么安排？请给分项金额，预留备用金190元。"
        for item in ("备用金90元","茶歇90元","备用金190元"):
            with self.book._db(write=True) as db:
                db.execute("UPDATE dialogue_turns SET text=?, mode='brief' WHERE id=?", (question,self.turn))
                db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",
                           (store.encode(dict(text="最终方案：宣传单100元，横幅110元，"+item+"。")),self.turn))
            self.assertEqual(self.load()["item"]["blocked"],"原回复存在待核对的数值")

    def test_explicit_evidence_replay_and_scope(self):
        page = lessons.handle(self.service,dict(room=self.room))
        self.assertFalse(page["liveDispatch"] or page["actionAllowed"])
        self.assertNotIn(self.answer,str(page))
        self.assertEqual(len(page["rows"]),1)
        self.assertEqual(lessons.handle(self.service,dict(room=key()))["rows"],[])
        command = self.confirm()
        self.assertEqual(self.load()["item"]["state"],"pending")
        for changes in (dict(method=self.answer),dict(method=""),dict(method="api_key=example"),
                        dict(source={}),dict(source=dict(command["change"]["source"],revision=True))):
            with self.assertRaises(store.Conflict):
                lessons.handle(self.service,dict(command,change=dict(command["change"],**changes)))
        stale = self.request("rejected")
        saved = lessons.handle(self.service,command)
        self.assertEqual(saved,lessons.handle(self.service,command))
        self.assertEqual(saved["item"]["observation"]["text"],"按报名人数采购，结余20元。")
        with self.assertRaises(store.Conflict):
            lessons.handle(self.service,stale)
        with self.book._db() as db:
            self.assertEqual(member_preferences.guidance(db,self.people[self.actor]),"")
            self.assertEqual(db.execute("SELECT count(*) FROM member_preferences WHERE field='lesson'").fetchone()[0],1)
        self.assertNotIn("按实际报名人数",str(member_preferences.handle(self.service,dict(actor=self.actor))))

    def test_recheck_before_use_and_stop(self):
        item = lessons.handle(self.service,self.confirm())["item"]
        ref = {k:item[k] for k in ("actor","turn","seal")}
        request = dict(self.body,revision=1,requestId=key(),lesson=ref)
        for changes in (dict(room=key()),dict(to=self.other),dict(mode="each"),dict(document={}),
                        dict(lesson=dict(ref,seal="0"*64))):
            with self.book._db(write=True) as db, self.assertRaises(store.Conflict):
                lessons.bind(db,dict(request,**changes))
        with self.book._db(write=True) as db:
            self.append(db,request)
            self.assertEqual(lessons.material(db,request["requestId"],self.people[self.actor],self.book),item["method"])
            self.assertIsNone(lessons.material(db,request["requestId"],self.people[self.other],self.book))
            self.assertIsNone(lessons.material(db,key(),self.people[self.actor],self.book))
        context = self.service._take()[3]
        self.assertEqual(context["lesson"],item["method"])
        self.assertNotIn("结余20",str(context))
        self.assertNotIn("preference",context)
        self.service.handle("lessons",self.request("stopped"))
        with self.book._db() as db:
            self.assertIsNone(lessons.material(db,request["requestId"],self.people[self.actor],self.book))
            self.assertEqual(store.quotation(db,self.room,dict(turn=self.turn,actor=self.actor))["text"],self.answer)

    def test_report_after_queue_never_starts(self):
        item = self.service.handle("lessons",self.confirm())["item"]
        ref = {k:item[k] for k in ("actor","turn","seal")}
        request = dict(self.body,revision=1,requestId=key(),lesson=ref)
        with self.book._db(write=True) as db:
            self.append(db,request)
        self.service.handle("lessons",self.request("reported"))
        self.assertIs(self.service._take(),False)
        with self.book._db() as db:
            self.assertEqual(store.replies(db,request["requestId"])[0]["state"],"cancelled")
        audit = self.service.handle("audit",dict(kind="memory",actor=self.actor))
        self.assertFalse(audit["partial"])
        self.assertEqual(len(audit["rows"]),2)
        for secret in ("按实际报名人数","结余20",self.answer):
            self.assertNotIn(secret,str(audit))

    def test_excluded(self):
        from . import room_context
        lessons.handle(self.service,self.confirm())
        with self.book._db(write=True) as db:
            room_context._setup(db)
            db.execute("INSERT INTO room_context_hidden VALUES(?,?)",(self.room,1))
        self.assertEqual(self.load()["item"]["state"],"stale")
        with self.assertRaises(store.Conflict):
            self.load(options=True)

    def test_bad_total(self):
        with self.book._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",
                       (store.encode(dict(text="印刷200元，纸张150元。")),self.turn))
        self.assertIn("数值",self.load()["item"]["blocked"])

    def test_unrated_conflict_has_a_separate_read_only_origin_and_no_promotion(self):
        question="预算为120元，买3本每本25元的书后，还剩多少钱？给出算式。"
        with self.book._db(write=True) as db:
            db.execute("UPDATE dialogue_turns SET text=? WHERE id=?",(question,self.turn))
            db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",
                       (store.encode(dict(text="120元 - (3本 × 25元/本) = 30元")),self.turn))
        self.mark("",1)
        page=self.service.handle("lessons",{"room":self.room})
        self.assertFalse(page["rows"])
        self.assertEqual(len(page["findings"]),1)
        self.assertEqual(page["findings"][0]["rating"],"automatic")
        self.assertEqual(page,self.service.handle("lessons",{"room":self.room}))
        item=self.load()["item"]
        self.assertIn("45 元",item["findings"][0])
        self.assertFalse(item["method"])
        with self.assertRaises(store.Conflict):
            self.service.handle("lessons",self.confirm())
        with self.assertRaises(store.Conflict):
            self.service.handle("lessons",self.request("reported",reason=" 多余空格"))
        action=self.request("reported",reason="计算后再做逆算，不能只看文字。")
        cleared=self.service.handle("lessons",action)
        self.assertEqual(cleared,self.service.handle("lessons",action))
        self.assertEqual(cleared["item"]["state"],"reported")
        self.assertEqual(cleared["item"]["reason"],action["change"]["reason"])
        self.mark("useful",2)
        page=self.service.handle("lessons",{"room":self.room})
        self.assertEqual(page["rows"][0]["state"],"reported")
        self.assertFalse(page["findings"])
        self.assertFalse(self.library(key())["methods"])

    def test_reuse_counts_current_feedback_not_private_destination_text(self):
        self.service.handle("lessons",self.confirm())
        req=self.transfer(key())
        with self.book._db(write=True) as db:
            self.append(db,req)
            db.execute("UPDATE dialogue_work SET status='answered',result=?,finished=? WHERE turn=?",
                       (store.encode(dict(text="另一话题的私密原文",contextMeter=dict(lessonUsed=True))),
                        store.now(),req["requestId"]))
        for rating,version in [("",0),("useful",1),("check",2),("",3)]:
            if version:
                self.service.handle("marks",dict(room=req["room"],turn=req["requestId"],actor=self.actor,
                    rating=rating,saved=False,version=version-1))
            current=self.load()["item"]
            usage=current["usage"]
            self.assertEqual(usage["used"],1)
            self.assertEqual(usage["other"],1)
            self.assertEqual(usage["ratings"][rating or "unrated"],1)
            self.assertEqual(sum(usage["ratings"].values()),1)
            self.assertNotIn("另一话题",str(current))
            self.assertNotIn(req["room"],str(current))

    def test_changed_result_and_hidden_idea_stop_use(self):
        lessons.handle(self.service,self.confirm())
        self.record(kind="visibility",hidePreview=True)
        self.assertEqual(self.load()["item"]["state"],"stale")
        self.assertNotIn("结余20",str(self.load(options=True)))
        self.record(kind="visibility",hidePreview=False)
        self.assertIsNone(self.load()["item"]["method"])
        self.record(kind="outcome",impact="refuted",text="后来发现算错了")
        self.assertFalse(self.load(options=True)["options"])

    def test_rating_and_error(self):
        command = self.confirm()
        self.mark("check",1)
        with self.assertRaises(store.Conflict):
            lessons.handle(self.service,command)
        self.mark("useful",2)
        with self.assertRaises(store.Conflict):
            lessons.handle(self.service,command)
        item = lessons.handle(self.service,self.request("reported"))["item"]
        self.assertEqual(item["state"],"reported")
        with self.assertRaises(store.Conflict):
            lessons.handle(self.service,dict(command,version=item["seal"]))

    def test_reject_and_revoke(self):
        self.assertEqual(lessons.handle(self.service,self.request("rejected"))["item"]["state"],"rejected")
        with self.assertRaises(store.Conflict):
            self.load(actor=self.other)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        with self.assertRaises(Refusal):
            self.load()

    def library(self,target,**query):
        return self.service.handle("lessons",dict(dict(op="methods",room=target,actor=self.actor),**query))

    def transfer(self,target):
        entry,=self.library(target)["methods"]
        self.assertEqual(set(entry),{"turn","source","number","at","method","seal"})
        return dict(self.body,kind="direct",title="",people=[self.actor],room=target,
                    requestId=key(),text="请核对采购方式。",lesson=dict(actor=self.actor,
                    **{k:entry[k] for k in ("turn","source","seal")}))

    def test_explicit_private_reuse_is_one_sender_and_destination_only(self):
        item=self.service.handle("lessons",self.confirm())["item"]
        target=key()
        query=self.library(target)
        self.assertNotIn(self.answer,str(query))
        self.assertNotIn(self.body["text"],str(query))
        self.assertNotIn("结余20",str(query))
        self.assertNotIn("option",str(query))
        self.assertNotEqual(query["methods"][0]["seal"],item["seal"])
        self.assertFalse(self.library(key(),actor=self.other)["methods"])
        req=self.transfer(target)
        for change in (dict(room=key()),dict(mode="each"),dict(people=[self.actor,self.other]),
                       dict(lesson=dict(req["lesson"],seal=item["seal"])),dict(quote={}),
                       dict(origin={}),dict(kind="group"),dict(to=self.other)):
            with self.assertRaises(store.Conflict), self.book._db(write=True) as db:
                lessons.bind(db,dict(req,**change))
        with self.book._db(write=True) as db:
            self.append(db,req)
            self.assertEqual(lessons.material(db,req["requestId"],self.people[self.actor],self.book),item["method"])
        self.assertEqual(self.load()["item"]["usage"],{"used":0,"other":0})
        context=self.service._take()[3]
        self.assertEqual(context["lesson"],item["method"])
        self.assertNotIn(self.answer,str(context))
        self.assertNotIn(self.body["text"],str(context))
        self.assertNotIn("结余20",str(context))
        self.service.handle("lessons",self.request("stopped"))
        self.assertFalse(self.library(target)["methods"])
        with self.book._db() as db:
            self.assertIsNone(lessons.material(db,req["requestId"],self.people[self.actor],self.book))

    def test_transfer_refuses_project_link_stale_origin_and_false_receipt(self):
        self.service.handle("lessons",self.confirm())
        req=self.transfer(key())
        with self.book._db(write=True) as db:
            self.append(db,req)
            db.execute("INSERT INTO dialogue_links VALUES(?,?,?)",(req["room"],key(),self.actor))
            self.assertIsNone(lessons.material(db,req["requestId"],self.people[self.actor],self.book))
        with self.assertRaises(store.Conflict):
            self.library(req["room"])
        self.record(kind="revise",text="改变实际安排")
        self.assertEqual(self.library(key())["methods"],[])
        with self.assertRaises(store.Conflict):
            self.library(key(),before=True)

    def test_source_eligibility_is_rechecked_for_new_drafts(self):
        self.service.handle("lessons",self.confirm())
        target=key()
        req=self.transfer(target)
        with self.book._db(write=True) as db:
            db.execute("INSERT INTO dialogue_links VALUES(?,?,?)",(self.room,key(),self.actor))
        self.assertEqual(self.library(target)["methods"],[])
        with self.assertRaises(store.Conflict), self.book._db(write=True) as db:
            self.append(db,req)
        with self.assertRaises(store.Conflict):
            self.library(target,includeRaw=True)
