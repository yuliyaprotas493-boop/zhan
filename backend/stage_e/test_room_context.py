"""Private, disposable SQLite partitions. Synthetic readings; no execution of a model."""
from concurrent.futures import ThreadPoolExecutor
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import digest
from . import dialogue, dialogue_store as store, personal_space, room_context as rc
from .dialogue_inference import _request
from .offline_inference import FINGERPRINT
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX


def uid():
    return str(uuid4())


class Context(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.open(True)
        self.room = uid()
        self.people = [bot_id("muse")]
        self.profiles = self.host.dialogue.profiles()

    def open(self, create=False):
        self.host = personal_space.open_space(self.root, create=create)
        session = dialogue.opened(self.host)
        session.__enter__()
        self.addCleanup(session.__exit__, None, None, None)
        self.host.dialogue.start()

    def call(self, body, want=200):
        status, data, kind = dispatch(self.host, PREFIX+"/dialogue/context", body)
        self.assertEqual((status, kind), (want, "json"), data.get("error"))
        if want == 200:
            self.assertIs(data["actionAllowed"], False)
            self.assertEqual(data["version"], 1)
        return data

    def view(self):
        return self.call(dict(op="detail", room=self.room))

    def change(self, op, **kwargs):
        info = self.view()
        row = info["row"]
        return dict(op=op, room=self.room, revision=row["revision"], session=info["session"],
                    job=(row["reading"] or {}).get("job", 0), n=row["state"]["n"], **kwargs)

    def add(self, text="这一轮", mode="ask", count=3000, window=4096, reply="保留原话",
            state="answered", after=False, quote=None):
        group = len(self.people)>1
        with self.host.deliberations._db(write=True) as db:
            revision = (db.execute("SELECT revision FROM dialogue_rooms WHERE id=?", (self.room,)).fetchone() or (0,))[0]
            key, connection = uid(), uid()
            body = dict(room=self.room, requestId=key, kind="group" if group else "direct", title="讨论" if group else "",
                        people=self.people, revision=revision, text=text, mode=mode, quote=quote,
                        to=self.people[0] if mode=="ask" else None, connection=connection)
            store.append(db, body, self.profiles, dict(revision=connection, model="测试", remaining=8),
                         lambda *args: "不应自动带入")
            job = None
            for job, in db.execute("SELECT job FROM dialogue_work WHERE turn=? ORDER BY job",(key,)).fetchall():
                result = dict(text=reply, prompt=count, completion=72, contextMeter=dict(window=window))
                db.execute("UPDATE dialogue_work SET status=?,finished=?,result=? WHERE job=?",
                           (state, store.now(), store.encode(result) if state=="answered" else None, job))
        if after:
            rc.after_answer(self.host.dialogue, self.room, job)
        return key, revision+1, job

    def test_review_in_member_profile_is_bound_to_current_lead_and_room(self):
        from . import dialogue_incidents
        self.people.append(bot_id("hubu"))
        self.add(mode="each",count=3650)
        def scope():
            return dialogue_incidents.handle(self.host.dialogue,dict(op="list",room=self.room))["scope"]
        one, two = self.people
        response=scope()
        self.assertTrue(response["compressionPending"])
        self.assertEqual((response["room"],response["lead"]),(self.room,one))
        self.call(dict(op="detail",room=self.room,viaLead=one))
        old=self.change("approve",viaLead=one)
        self.call(self.change("policy",viaLead=one,auto=True,threshold=1),409)
        self.host.dialogue.handle("board",dict(room=self.room,boardVersion=0,revision=1,requestId=uid(),
                                               change=dict(type="lead",person=two)))
        self.call(old,409)
        self.call(dict(op="detail",room=self.room,viaLead=one),409)
        self.assertTrue(scope()["compressionPending"])
        self.call(self.change("approve",viaLead=two))
        self.assertFalse(scope()["compressionPending"])
        self.call(self.change("reject",viaLead=two),409)

    def test_empty_note_unknown_and_real_reading(self):
        self.assertEqual(self.call(dict(op="list"))["rows"], [])
        self.add("私有笔记", "note")
        self.assertIsNone(self.view()["row"]["reading"])
        self.add("成员职责", "lookup")
        self.assertIn("没有模型回复", self.view()["row"]["reason"])
        self.add(state="unknown")
        self.assertIn("未确认", self.view()["row"]["reason"])
        self.add(window=None)
        row = self.view()["row"]
        self.assertFalse(row["pending"])
        self.assertEqual(row["reading"]["prompt"], 3000)
        self.assertNotIn("window", row["reading"])
        self.assertIn("窗口", row["reason"])
        self.add(window=10)
        self.assertIn("超出", self.view()["row"]["reason"])
        self.add(count=True)
        self.assertIn("输入和输出", self.view()["row"]["reason"])
        self.add(count=2999)
        self.assertFalse(self.view()["row"]["pending"])
        self.add(count=3000)
        self.assertTrue(self.view()["row"]["pending"])
        self.assertEqual(dispatch(self.host, PREFIX+"/dialogue/attention", None)[1]["context"],1)
        self.add("本机私记", "note")
        row, = self.call(dict(op="list"))["rows"]
        self.assertEqual(row["reading"]["turn"], row["revision"]-1)
        self.assertTrue(row["pending"])
        self.assertNotIn("本机私记", str(row))

    def test_auto_threshold_persisted_before_extract_and_reopen(self):
        self.add("原始提问", count=100)
        self.call(self.change("policy", auto=True, threshold=75))
        self.add("续问", count=2999, after=True)
        self.assertIsNone(self.view()["current"])
        self.add("高水位", reply="原话"*250, after=True)
        saved = self.view()
        self.assertEqual(saved["events"][0]["op"], "automatic")
        self.assertEqual(len(saved["events"][0]["seal"]), 64)
        self.assertEqual(len(saved["current"]["rounds"]), 3)
        reply = saved["current"]["rounds"][-1]["lines"][1]
        self.assertTrue(reply["clipped"])
        self.assertEqual((reply["text"],reply["tail"]),("原话"*18,"原话"*18))
        self.assertFalse(saved["row"]["pending"])
        with self.host.deliberations._db() as db:
            raw, = db.execute("SELECT original FROM room_context_archive").fetchone()
            self.assertEqual(loads(raw)[-1]["replies"][0]["text"], "原话"*250)
            self.assertEqual(len(store.turns(db, self.room)), 3)
        stale = self.change("withdraw")
        self.host.dialogue.close()
        self.open()
        self.assertEqual(self.view()["current"], saved["current"])
        self.call(stale,409)

    def test_prefix_only_archive_is_verified_without_rewriting(self):
        question, answer = "旧问"*50, "旧答"*80
        self.add(question,reply=answer)
        self.call(self.change("manual"))
        with self.host.deliberations._db(write=True) as db:
            raw, = db.execute("SELECT original FROM room_context_archive").fetchone()
            saved, = db.execute("SELECT event FROM room_context_log").fetchone()
            event = loads(saved)
            event.pop("excerptVersion")
            event["seal"] = digest([self.room,1,loads(raw)])
            lines = event["excerpt"][0]["lines"]
            lines[0] = dict(name="我",text=question[:48],clipped=True)
            lines[1] = dict(name=lines[1]["name"],text=answer[:72],clipped=True)
            db.execute("UPDATE room_context_archive SET seal=?", (event["seal"],))
            db.execute("UPDATE room_context_log SET event=?", (store.encode(event),))
        current = self.view()["current"]
        self.assertEqual(current, dict(rounds=event["excerpt"]))
        req = _request(FINGERPRINT,self.profiles[self.people[0]],"继续",[],"",excerpt=current)
        self.assertIn(answer[:72]+"…",req["prompt"])
        self.add("新问")
        self.call(self.change("manual"))
        with self.host.deliberations._db() as db:
            self.assertEqual(db.execute("SELECT original,seal FROM room_context_archive WHERE n=1").fetchone(),
                             (raw,event["seal"]))
            self.assertEqual(db.execute("SELECT event FROM room_context_log WHERE n=1").fetchone(),
                             (store.encode(event),))

    def test_tail_and_version_must_match_the_sealed_source(self):
        self.add("初稿"+"问"*80+"最终更正",reply="初步答复"+"答"*80+"请按新版执行")
        output = self.call(self.change("manual"))
        question, reply = output["current"]["rounds"][0]["lines"]
        self.assertEqual(question["text"],"初稿"+"问"*22)
        self.assertEqual(question["tail"],"问"*20+"最终更正")
        self.assertEqual(reply["tail"],"答"*30+"请按新版执行")
        with self.host.deliberations._db() as db:
            raw, = db.execute("SELECT event FROM room_context_log").fetchone()
        for bad in ({"excerptVersion":1},{"excerptVersion":3},{"excerptVersion":True},{}):
            event = dict(loads(raw),**bad)
            if not bad:
                event["excerpt"][0]["lines"][0]["tail"] = "未经确认"
            with self.host.deliberations._db(write=True) as db:
                db.execute("UPDATE room_context_log SET event=?", (store.encode(event),))
            self.assertIsNone(self.view()["current"])

    def test_policy_validation_immediate_effect_and_history(self):
        self.add(count=200)
        policy = self.change("policy", auto=True, threshold=5)
        for bad in (dict(threshold=0), dict(threshold=True), dict(threshold=101), dict(auto=1),
                    dict(session=uid()), dict(room=uid()), dict(n=False), dict(text="篡改")):
            self.call({**policy, **bad},409)
        accepted = self.call(policy)
        self.assertEqual([e["op"] for e in accepted["events"]], ["automatic", "policy"])
        self.call(policy,409)
        self.call(self.change("manual"),409)
        for value in range(80,88):
            self.call(self.change("policy",auto=False,threshold=value))
        events = self.view()["events"]
        self.assertEqual(len(events),8)
        page = self.call(dict(op="detail", room=self.room, before=events[-1]["n"]))
        self.assertEqual([e["op"] for e in page["events"]], ["automatic", "policy"])

    def test_reject_manual_and_withdraw_do_not_recapture(self):
        key, _, _ = self.add("老材料")
        self.call(self.change("reject"))
        self.assertFalse(self.view()["row"]["pending"])
        self.call(self.change("approve"),409)
        self.call(self.change("manual"))
        self.call(self.change("withdraw"))
        self.assertIsNone(self.view()["current"])
        self.assertFalse(self.view()["row"]["can"])
        self.call(self.change("policy",auto=True,threshold=1))
        self.add("新材料", after=True)
        self.assertNotIn("老材料", str(self.view()["current"]))
        last, number, _ = self.add("确认一下")
        with self.host.deliberations._db() as db:
            data = dialogue._context(db,self.room,last,number,self.profiles[self.people[0]],personal=True)
            self.assertNotIn("老材料",str(data))
            self.assertIn("新材料",str(data))
            self.assertEqual(store.quotation(db,self.room,dict(turn=key,actor="me"))["text"],"老材料")

    def test_only_complete_attributed_same_room_turns(self):
        self.people.append(bot_id("hubu"))
        note, _, _ = self.add("孤立私记", "note")
        self.add("成员职责", "lookup")
        self.add("讨论事项", "each", quote=dict(turn=note, actor="me"))
        output = self.call(self.change("approve"))
        current = output["current"]
        self.assertEqual(len(current["rounds"][0]["lines"]), 3)
        self.assertEqual([x["turn"] for x in current["rounds"]],[3])
        for forbidden in ("孤立私记","不应自动带入","成员职责"):
            self.assertNotIn(forbidden,str(output))
        wrong=self.room
        self.room=uid()
        self.add("同名话题", "each")
        self.assertIsNone(self.view()["current"])
        with self.host.deliberations._db() as db:
            self.assertIsNone(rc.material(db, wrong, 3))
            self.assertIsNone(rc.material(db, self.room, 6))
            self.assertEqual(rc.material(db,wrong,4),current)

    def test_stale_job_busy_double_decision_and_evidence_damage(self):
        self.add()
        first=self.change("approve")
        self.add()
        self.call(first,409)
        second=self.change("approve")
        with ThreadPoolExecutor(max_workers=2) as pool:
            def decide(op):
                return dispatch(self.host,PREFIX+"/dialogue/context",dict(second,op=op))[0]
            self.assertEqual(sorted(pool.map(decide,["approve","approve"])),[200,409])
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE room_context_archive SET original='[]'")
        damaged=self.view()
        self.assertIsNone(damaged["current"])
        self.assertIn("核对失败",damaged["warning"])
        self.add(state="running")
        self.assertTrue(self.view()["row"]["busy"])
        self.call(self.change("withdraw"),409)

    def test_auto_failure_keeps_question_and_review_option(self):
        self.add(count=100)
        self.call(self.change("policy",auto=True,threshold=75))
        with patch.object(rc,"_extract",side_effect=ValueError()):
            self.add("未丢失",after=True)
        self.assertTrue(self.view()["row"]["pending"])
        with self.host.deliberations._db() as db:
            self.assertEqual(store.turns(db,self.room)[-1]["text"],"未丢失")
            self.assertFalse(db.execute("SELECT * FROM room_context_archive").fetchall())
        self.assertIn("未丢失",str(self.call(self.change("approve"))["current"]))

    def test_real_request_builder_only_replaces_when_fit(self):
        self.add("资料"*200,reply="回答"*220)
        self.call(self.change("manual"))
        key, number, _ = self.add("继续核对")
        with self.host.deliberations._db() as db:
            person=self.profiles[self.people[0]]
            self.assertNotIn("excerpt",dialogue._context(db,self.room,key,number,person))
            data=dialogue._context(db,self.room,key,number,person,personal=True)
        meter={}
        data["history"].append(dict(name="我",text="明确引用",required=True))
        req=_request(FINGERPRINT,person,**data,meter=meter,preference="简短")
        self.assertTrue(meter["excerptUsed"])
        self.assertEqual(meter["replaced"],2)
        self.assertEqual(meter["included"],1)
        self.assertIn("明确引用", req["prompt"])
        self.assertIn("简短", req["prompt"])
        self.assertIn("资料"*12+"…"+"资料"*12,req["prompt"])
        self.assertNotIn("资料"*13,req["prompt"])
        base=_request(FINGERPRINT,person,**dict(data,excerpt=None),preference="简短")
        self.assertLess(meter["excerptDeltaBytes"],0)
        self.assertEqual(meter["excerptAdded"],0)
        self.assertEqual(meter["excerptDeltaBytes"],len(req["prompt"].encode())-len(base["prompt"].encode()))
        self.assertNotIn(self.room,req["prompt"])
        data["text"]="很"*1080
        candidate=_request(FINGERPRINT,person,**data,meter=meter)
        self.assertFalse(meter["excerptUsed"])
        self.assertNotIn("excerptDeltaBytes",meter)
        self.assertNotIn("replaced",meter)
        del data["excerpt"]
        self.assertEqual(candidate,_request(FINGERPRINT,person,**data))

    def test_quote_replaces_only_its_exact_attributed_excerpt_line(self):
        self.people.append(bot_id("hubu"))
        key, _, _ = self.add("旧预算"+"数"*100+"以300元为准","each",reply="两人相同答复")
        current = self.call(self.change("approve"))["current"]
        person = self.profiles[self.people[0]]
        for actor in ("me",self.people[0]):
            item, number, _ = self.add("请核对这一条","each",quote=dict(turn=key,actor=actor))
            with self.host.deliberations._db() as db:
                data = dialogue._context(db,self.room,item,number,person,personal=True)
            lines = data["excerpt"]["rounds"][0]["lines"]
            self.assertEqual([line["name"] for line in lines],
                             [line["name"] for i,line in enumerate(current["rounds"][0]["lines"])
                              if i != (0 if actor=="me" else 1)])
            meter = {}
            req = _request(FINGERPRINT,person,**data,meter=meter,answer_depth="brief",preference="给依据")
            self.assertTrue(meter["preferenceUsed"] and meter["answerDepthUsed"])
            self.assertEqual(meter["required"],1)
            prompt = req["prompt"]
            self.assertEqual(prompt.count("以300元为准"),1)
            self.assertEqual(prompt.count("两人相同答复"),2)
            self.assertIn("数"*100 if actor=="me" else "…"+"数"*17+"以300元为准",prompt)
            base = _request(FINGERPRINT,person,**dict(data,excerpt=None),answer_depth="brief",preference="给依据")
            if actor=="me":
                # With the long question mandatory, both short answers fit verbatim.
                self.assertEqual(req,base)
                self.assertFalse(meter["excerptUsed"])
                self.assertEqual(meter["excerptSkip"],"no_saving")
            else:
                self.assertTrue(meter["excerptUsed"])
                self.assertEqual(meter["excerptAdded"],0)
                self.assertEqual(meter["excerptDeltaBytes"],len(prompt.encode())-len(base["prompt"].encode()))
            self.assertNotIn(key,prompt)
            self.assertEqual(self.view()["current"],current)

    def test_added_bytes_include_serialization_and_do_not_change_the_reading(self):
        self.add('含"引号"和换行\n<|测试|>🙂',reply="简答")
        excerpt = self.call(self.change("manual"))["current"]
        args = (FINGERPRINT,self.profiles[self.people[0]],"续问",[],"")
        meter = {}
        req = _request(*args,excerpt=excerpt,meter=meter)
        base = _request(*args)
        delta = len(req["prompt"].encode())-len(base["prompt"].encode())
        self.assertGreater(delta,0)
        self.assertEqual(meter["excerptAdded"],2)
        self.assertEqual(meter["excerptDeltaBytes"],delta)
        info = dict(prompt=200,completion=15,contextMeter=meter)
        for value in (delta,0,-delta,True,1.5,2**53):
            meter["excerptDeltaBytes"] = value
            reading,reason = rc._measurement(1,1,10,'{"name":"甲"}',"引擎",store.encode(info))
            self.assertEqual(reason,"")
            self.assertEqual(reading["excerptAdded"],2)
            self.assertEqual(reading.get("excerptDeltaBytes"),value if type(value) is int and value<2**53 else None)
            self.assertEqual((reading["prompt"],reading["completion"],reading["window"]),(200,15,4096))

    def test_short_or_break_even_preserves_exact_request_and_meter(self):
        person = self.profiles[self.people[0]]
        for length in (12,49,73):
            with self.subTest(length=length):
                text,answer = "问"*length,"答"*length
                history = [dict(turn=1,name="我",text=text),dict(turn=1,name="甲",text=answer)]
                rounds = rc._extract([dict(turn=1,text=text,replies=[history[1]])])
                args = (FINGERPRINT,person,"后续问题",history,"")
                stale = dict(excerptUsed=True,excerptAdded=5,excerptDeltaBytes=-1,replaced=1)
                options = dict(preference="保留修正",answer_depth="brief")
                ordinary = {}
                base = _request(*args,**options,meter=ordinary)
                request = _request(*args,**options,excerpt=dict(rounds=rounds),meter=stale)
                self.assertEqual(request,base)
                self.assertEqual(stale,dict(ordinary,excerptUsed=False,excerptSkip="no_saving"))
                info = dict(prompt=200,completion=15,contextMeter=stale)
                reading,_ = rc._measurement(1,1,10,'{"name":"甲"}',"引擎",store.encode(info))
                self.assertEqual(reading["excerptSkip"],"no_saving")
                self.assertNotIn("excerptDeltaBytes",reading)

    def test_complete_unchanged_turns_need_no_extra_serialization(self):
        history = [dict(name="我",text="原问",turn=1),dict(name="甲",text="原答",turn=1)]
        data = {"前文":[{"署名":r["name"],"正文":r["text"]} for r in history]}
        req = dict(prompt=store.encode(data))
        rounds = rc._extract([dict(turn=1,text="原问",replies=[history[1]])])
        def build():
            self.fail("完整原文不应重复序列化")
        self.assertIs(rc.fit_excerpt(data,build,req,dict(rounds=rounds),2,320,4096,{},history),req)

    def test_restored_partial_turn_and_intact_recent_round_are_counted_separately(self):
        person = self.profiles[self.people[0]]
        older = [dict(name="我",text="早问"+"问"*660,turn=1),dict(name="甲",text="早答"+"答"*660,turn=1)]
        recent = [dict(name="我",text="新问",turn=2),dict(name="乙",text="新答",turn=2)]
        rounds = rc._extract([dict(turn=q["turn"],text=q["text"],replies=[r]) for q,r in (older,recent)])
        args = (FINGERPRINT,person,"续问",older+recent,"")
        base_meter, meter = {}, {}
        base = _request(*args,meter=base_meter)
        selected = _request(*args,meter=meter,excerpt=dict(rounds=rounds))
        self.assertEqual((base_meter["omitted"],base_meter["shortened"]),(1,1))
        self.assertEqual((meter["excerptAdded"],meter["replaced"],meter["included"]),(1,1,2))
        self.assertEqual((meter["omitted"],meter["shortened"]),(0,0))
        self.assertEqual(meter["excerptDeltaBytes"],len(selected["prompt"].encode())-len(base["prompt"].encode()))
        self.assertLess(meter["excerptDeltaBytes"],0)
        for word in ("早问","早答","新问","新答"):
            self.assertEqual(selected["prompt"].count(word),1)
        self.assertNotIn('"轮次":2',selected["prompt"])

    def test_full_window_preserves_optional_and_required_verbatim(self):
        # Exactly enough space for the accepted input, none for older extracts.
        history=[dict(name="甲",text="最近的一句",turn=9),dict(name="我",text="特别引用",required=True)]
        data={"前文":[{"署名":r["name"], "正文":r["text"]} for r in history],
              "用户本次提问":"下一个问题","个人工作偏好（仅供参考，服从本次问题）":"简洁"}
        def build():
            return dict(prompt=store.encode(data))
        original=build()
        excerpt=dict(rounds=[dict(turn=2,lines=[dict(name="我",text="较早原文",clipped=False)])])
        meter=dict(required=1, included=2, omitted=0, shortened=0, preferenceUsed=True)
        limit=len(original["prompt"].encode())+320+16
        candidate=rc.fit_excerpt(data,build,original,excerpt,2,320,limit,meter,history)
        self.assertIs(candidate,original)
        self.assertEqual(build(),original)
        self.assertFalse(meter["excerptUsed"])
        self.assertEqual(meter["included"],2)
