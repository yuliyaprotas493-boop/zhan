"""Private SQL journal and real Dialogue paths. The unit test engine is a fixture."""
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import digest
from . import auto_handoffs, dialogue, dialogue_store as store, offline_inference as local, personal_space
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX


def uid():
    return str(uuid4())


class AutoHandoffs(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.a, self.b, self.c = (bot_id(k) for k in ("muse","hubu","xingbu"))
        self.people = [self.a,self.b,self.c]
        self.room = uid()
        self.prompts = []
        self.enterContext(patch.object(dialogue,"verify",return_value=dict(fingerprint=local.FINGERPRINT)))
        self.enterContext(patch.object(local,"generate",side_effect=self.engine))
        self.open(True)
        self.connect(3)
        self.source = self.post(mode="ask",to=self.a,quote=None,revision=0,text="物资准备")
        self.call(self.source)
        self.finish()
        self.intent = self.post()

    def open(self, create=False):
        self.host = personal_space.open_space(self.home,create=create)
        self.enterContext(dialogue.opened(self.host))
        self.service = self.host.dialogue
        # Deterministic claim points for interruption and restart tests.
        # No production model loader or model process is invoked.
        self.service.start()
        self.service.available = "单元测试"
        self.service.ceiling = 10
        self.service.fingerprint = local.FINGERPRINT

    def connect(self,limit):
        return self.call(dict(model=self.service.available,limit=limit,
                              revision=self.service.revision),"/connection")

    def call(self, body=None, suffix="", want=200):
        status, data, kind = dispatch(self.host, PREFIX+"/dialogue"+suffix, body)
        self.assertEqual((status,kind),(want,"json"),data)
        if want==200:
            self.assertFalse(data["actionAllowed"])
        return data

    def engine(self, root, req, **kwargs):
        prompt = req["prompt"].split("<|im_start|>user\n",1)[1].split("<|im_end|>",1)[0]
        self.prompts.append(loads(prompt))
        text = ("原话"+("甲"*80)+"结尾","复核"+("乙"*85)+"末尾","最后建议")[min(len(self.prompts),3)-1]
        return dict(raw=store.encode(dict(text=getattr(self,"answer_text",text))),engine=local.FINGERPRINT,request=digest(req),
                    counts=dict(prompt=70,completion=24,total=94),elapsedMs=2)

    def post(self, **overrides):
        base = dict(requestId=uid(),room=self.room,kind="group",people=self.people,title="物资",
                    revision=1,mode="roundtrip",text="哪些地方还需调整？",to=self.b,
                    quote=dict(turn=self.source["requestId"],actor=self.a) if hasattr(self,"source") else None,
                    connection=self.service.revision)
        return {**base, **overrides}

    def finish(self):
        job = self.service._take()
        self.assertTrue(job)
        self.service._respond(*job)

    def handoff(self):
        row, = self.call(dict(room=self.room),"/handoffs")["rows"]
        return row

    def states(self):
        return [p["state"] for p in self.handoff()["members"]]

    def test_one_request_two_reservations_and_two_exact_receipts(self):
        first = self.call(self.intent)
        self.assertEqual(first["receipt"],dict(room=self.room,requestId=self.intent["requestId"],turn=2))
        self.assertEqual((first["usage"]["remaining"],first["usage"]["reserved"]),(0,2))
        self.assertEqual(self.states(),["queued","queued"])
        self.assertEqual(self.call(self.intent)["receipt"],first["receipt"])
        self.call(dict(self.intent,to=self.c),want=409)
        self.call(self.post(),want=409)
        self.assertEqual(len(self.prompts),1)
        jobs = self.call(dict(room=self.room),"/jobs")["rows"][0]
        a,b = jobs["members"]
        self.assertEqual((a["actor"],b["actor"],a["after"],b["after"]),(self.b,self.a,[],[a["job"]]))
        with self.host.deliberations._db() as db:
            self.assertFalse(auto_handoffs.may_start(self.service,db,self.intent["requestId"],
                                                     self.room,self.service.profiles()[self.a]))
        self.finish()
        outward, pending = self.handoff()["members"]
        self.assertTrue(outward["received"])
        self.assertNotIn("returned",outward["links"][0])
        self.assertIsNone(pending["received"])
        self.assertEqual(self.call()["usage"]["reserved"],1)
        self.finish()
        self.assertIsNone(self.service._take())
        one,two = self.call(suffix="/"+self.room)["turns"]
        source, = one["replies"]
        review, final = two["replies"]
        self.assertEqual([r["contextMeter"]["required"] for r in (review,final)],[1,2])
        self.assertEqual([p["你的角色"] for p in self.prompts],[r["name"] for r in (source,review,final)])
        original = {"署名":source["name"],"正文":source["text"]}
        self.assertEqual(self.prompts[1]["前文"][-1],original)
        self.assertEqual(self.prompts[2]["前文"][-2:],[original,{"署名":review["name"],"正文":review["text"]}])
        self.assertEqual([p["用户本次提问"] for p in self.prompts[1:]],[two["text"]]*2)
        self.assertNotIn(self.room,str(self.prompts))
        self.assertNotIn(two["id"],str(self.prompts))
        row = self.handoff()
        self.assertEqual(row["mode"],"roundtrip")
        out, back = row["members"]
        self.assertTrue(out["received"] and back["received"])
        self.assertEqual([l["turn"] for l in out["links"]+back["links"]],[1,2])
        self.assertTrue(all(l["clipped"] for l in out["links"]+back["links"]))
        self.assertEqual(out["links"][0]["returned"],dict(turn=2,actor=self.a,received=back["received"],
                         at=back["at"],quote=dict(turn=two["id"],actor=self.b)))
        for who in (self.a,self.b):
            view = self.call(dict(actor=who),"/handoffs")["rows"]
            self.assertEqual([r["actor"] for r in view],[self.a,self.b])
            self.assertNotIn("preview",str(view))
        self.assertFalse(self.call(dict(actor=self.c),"/handoffs")["rows"])
        self.call(dict(room=self.room,revision=2,draft=dict(turn=2,actor=self.b,source=1,author=self.a)),
                  "/handoffs",409)
        self.assertEqual(self.call()["usage"]["used"],3)
        self.service.close()
        self.open()
        self.assertEqual(self.handoff(),row)
        self.assertEqual(self.call(self.intent)["receipt"],first["receipt"])
        self.assertIsNone(self.service._take())
        self.assertEqual(len(self.prompts),3)

    def test_worker_finishes_without_further_client_requests(self):
        done = Event()
        def observe():
            if len(self.prompts)==3:
                done.set()
        with patch.object(self.service,"changed",side_effect=observe):
            self.service.thread = Thread(target=self.service._run,daemon=True)
            self.service.thread.start()
            self.call(self.intent)
            self.assertTrue(done.wait(6))
        self.assertEqual(self.states(),["answered","answered"])
        self.assertEqual(len(self.prompts),3)

    def test_plain_ask_does_not_trigger_return(self):
        self.call(dict(self.intent,mode="ask"))
        self.finish()
        self.assertIsNone(self.service._take())
        self.assertEqual(self.states(),["answered"])
        self.assertNotIn("returned",self.handoff()["members"][0]["links"][0])
        self.assertEqual(len(self.prompts),2)

    def test_invalid_routes_never_reserve_anything(self):
        for bad in (dict(to=self.a),dict(to=[self.b]),dict(to="me"),dict(to=self.b,kind="direct"),
                    dict(room=uid()),dict(revision=0),dict(quote=None),dict(quote=1),
                    dict(quote=dict(turn=self.source["requestId"],actor=self.b)),
                    dict(quote=dict(turn=self.source["requestId"],actor="me")),
                    dict(quote={**self.intent["quote"],"text":"换过原文"}),
                    dict(people=[self.b,self.c]),dict(lead=self.a),dict(origin={}),dict(lesson={}),
                    dict(document={}),dict(planOnly=True),dict(connection=uid()),dict(auto=True)):
            with self.subTest(bad=bad):
                self.call(self.post(**bad),want=409)
        held = self.post()
        self.call(dict(room=self.room,requestId=held["requestId"]),"/resolve")
        self.call(held,want=409)  # A withdrawn browser ticket cannot land late.
        with patch.object(self.host,"personal_space",False):
            self.call(self.intent,want=403)
        frozen = self.service.profiles()
        for who in (self.a,self.b):
            changed = {**frozen,who:dict(frozen[who],status="paused")}
            with patch.object(self.service,"profiles",return_value=changed):
                self.call(self.intent,want=409)
        with self.host.deliberations._db(write=True) as db:
            db.execute("INSERT INTO dialogue_links VALUES(?,?,?)",(self.room,uid(),self.a))
        self.call(self.intent,want=409)
        self.assertEqual(self.call()["usage"]["reserved"],0)
        self.assertEqual(len(self.prompts),1)

    def test_cannot_quote_same_author_from_another_group(self):
        separate = self.post(room=uid(),mode="note",quote=None,revision=0,to=None,text="另一群私有")
        self.call(separate)
        self.call(self.post(room=separate["room"]),want=409)
        self.call(self.intent)
        self.finish()
        self.finish()
        self.assertNotIn(separate["text"],str(self.prompts))
        self.assertEqual(len(self.call(suffix="/"+separate["room"])["turns"]),1)

    def test_short_grant_or_unavailable_route_fails_atomically(self):
        self.connect(0)
        self.connect(2)
        self.call(self.post(),want=409)
        self.connect(0)
        self.connect(3)
        self.call(self.intent,want=409)  # A paused message cannot use a replacement grant.
        for actor in (self.a,self.b):
            with patch("stage_e.member_preferences.routes",return_value={actor:dict(model=None)}):
                self.call(self.post(),want=409)
        self.assertEqual(self.call()["usage"]["reserved"],0)
        self.assertEqual(len(self.call(suffix="/"+self.room)["turns"]),1)

    def pause_other_after_claim(self, *, returning):
        self.call(self.intent)
        if returning:
            self.finish()
        claim=self.service._take()
        count=len(self.prompts)
        registry=self.host.ports["C"].target.registry(self.host.scope["org_id"])
        registry.pause_member(self.b if returning else self.a)
        self.service._respond(*claim)
        self.assertEqual(self.states(),["answered","unknown"] if returning else ["unknown","cancelled"])
        self.assertIsNone(self.service._take())
        self.assertEqual(self.call()["usage"]["reserved"],0)
        self.assertEqual(len(self.prompts),count)

    def test_author_paused_after_first_claim_stops_pair(self):
        self.pause_other_after_claim(returning=False)

    def test_recipient_paused_after_return_claim_stops_pair(self):
        self.pause_other_after_claim(returning=True)

    def test_stop_before_first_answer_cancels_remaining_and_does_not_redeliver(self):
        self.call(self.intent)
        first = self.service._take()
        self.call(dict(requestId=self.intent["requestId"]),"/stop")
        self.service._respond(*first)
        self.call(self.intent)
        self.assertEqual(self.states(),["unknown","cancelled"])
        usage = self.call()["usage"]
        self.assertEqual((usage["unknown"],usage["reserved"],usage["used"]),(1,0,2))
        self.assertIsNone(self.service._take())
        self.assertEqual(len(self.prompts),1)

    def test_stop_between_jobs_or_disconnect_cancels_return(self):
        self.call(self.intent)
        self.finish()
        self.connect(0)
        self.assertEqual(self.states(),["answered","cancelled"])
        self.connect(3)
        self.call(self.intent)
        self.assertIsNone(self.service._take())
        self.assertNotIn("returned",self.handoff()["members"][0]["links"][0])
        self.assertEqual(len(self.prompts),2)

    def test_grant_revocation_between_jobs(self):
        self.call(self.intent)
        self.finish()
        marker = self.home/"desk"/"DELIBERATIONS_REVOKED"
        marker.touch()
        self.call(want=403)
        marker.unlink()
        self.assertIsNone(self.service._take())
        self.assertEqual(self.states(),["answered","cancelled"])
        self.assertIsNone(self.call()["usage"]["model"])
        self.assertEqual(len(self.prompts),2)

    def test_restart_with_unconfirmed_first_result_does_not_run_return(self):
        self.call(self.intent)
        self.assertTrue(self.service._take())
        self.service.close()
        self.open()
        self.call(self.intent)
        self.assertEqual(self.states(),["unknown","cancelled"])
        page = self.call(dict(op="list",room=self.room),"/incidents")
        self.assertEqual(page["pending"],2)
        usage = self.call()["usage"]
        for row in page["rows"]:
            self.assertEqual((row["mode"],row["lead"]),("roundtrip",False))
            decision = "checked" if row["state"]=="unknown" else "stopped"
            payload = dict(op="settle",room=self.room,job=row["job"],session=page["session"],
                           proof=row["proof"],decision=decision)
            self.call(payload,"/incidents")
            self.call(payload,"/incidents",409)
        self.assertEqual(self.call(dict(op="list",history=True),"/incidents")["settled"],2)
        self.assertEqual(self.call()["usage"],usage)
        self.assertEqual(usage["reserved"],0)
        self.assertIsNone(self.service._take())
        self.assertEqual(len(self.prompts),1)

    def test_unverified_outbound_answer_cannot_trigger_return(self):
        self.call(self.intent)
        self.finish()
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_remove(result,'$.handoff') WHERE actor=?",(self.b,))
        self.assertFalse(self.service._take())
        self.assertEqual(self.states(),["answered","cancelled"])
        self.assertIsNone(self.handoff()["members"][0]["received"])
        self.assertEqual(len(self.prompts),2)

    def test_changed_grant_or_frozen_profiles_prevent_dispatch(self):
        self.call(self.intent)
        profiles = self.service.profiles()
        key = self.intent["requestId"]
        with self.host.deliberations._db() as db:
            with patch.object(self.service,"revision",uid()):
                self.assertFalse(auto_handoffs.may_start(self.service,db,key,self.room,profiles[self.b]))
        self.finish()
        with patch.object(self.service,"profiles",return_value={**profiles,self.b:dict(profiles[self.b],status="paused")}):
            self.assertFalse(self.service._take())
        self.assertEqual(self.states(),["answered","cancelled"])
        self.assertEqual(len(self.prompts),2)

    def test_invalid_receipt_or_source_never_marks_a_return(self):
        self.call(self.intent)
        self.finish()
        self.finish()
        key = self.intent["requestId"]
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_set(result,'$.text','改动') WHERE actor=? AND turn=?",
                       (self.b,key))
        first,back = self.handoff()["members"]
        self.assertIsNotNone(first["received"])
        self.assertIsNone(back["received"])
        self.assertNotIn("returned",first["links"][0])
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_remove(result,'$.handoff') WHERE actor=?",(self.b,))
        self.assertTrue(all(p["received"] is None for p in self.handoff()["members"]))

    def test_restart_between_jobs_keeps_only_outward_proof(self):
        self.call(self.intent)
        self.finish()
        before = self.handoff()["members"][0]
        self.service.close()
        self.open()
        self.connect(3)
        self.call(self.intent)
        outward,back = self.handoff()["members"]
        self.assertEqual(outward,before)
        self.assertEqual(back["state"],"cancelled")
        self.assertEqual(self.call()["usage"]["remaining"],1)
        self.assertIsNone(self.service._take())
        self.assertEqual(len(self.prompts),2)

    def test_restart_during_return_charges_unknown_once(self):
        self.call(self.intent)
        self.finish()
        self.assertTrue(self.service._take())
        self.service.close()
        self.open()
        self.call(self.intent)
        self.assertEqual(self.states(),["answered","unknown"])
        self.assertNotIn("returned",self.handoff()["members"][0]["links"][0])
        usage = self.call()["usage"]
        self.assertEqual((usage["unknown"],usage["used"],usage["reserved"]),(1,3,0))
        self.assertIsNone(self.service._take())
        self.assertEqual(len(self.prompts),2)

    def test_failed_first_call_does_not_interrupt_another_group(self):
        self.connect(0)
        self.connect(4)
        self.call(self.post())
        sibling = self.post(room=uid(),revision=0,mode="ask",to=self.c,quote=None)
        self.call(sibling)
        with patch.object(local,"generate",side_effect=ValueError("isolated engine failure")) as failed:
            self.finish()
            failed.assert_called_once()
        self.assertEqual(self.states(),["unknown","cancelled"])
        self.assertEqual(self.call()["usage"]["reserved"],1)
        next_job = self.service._take()
        self.assertEqual(next_job[1],sibling["requestId"])
        self.service._respond(*next_job)
        self.assertIsNone(self.service._take())
        self.assertEqual(self.call()["usage"]["unknown"],1)
        self.assertEqual(len(self.prompts),2)

    def test_changed_source_before_dispatch_cancels_both_jobs(self):
        self.call(self.intent)
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_set(result,'$.text','修改后') WHERE turn=?",
                       (self.source["requestId"],))
        self.assertFalse(self.service._take())
        jobs = self.call()["rooms"][0]["jobs"]
        self.assertEqual([p["state"] for p in jobs],["cancelled","cancelled"])
        self.assertEqual(self.call()["usage"]["remaining"],2)
        self.call(dict(room=self.room),"/handoffs",409)
        self.assertEqual(len(self.prompts),1)

    def test_swarm_round_trip_is_one_pair_and_never_broadcasts(self):
        self.connect(0)
        self.connect(6)
        room = uid()
        initial = self.post(room=room,kind="swarm",mode="brief",lead=self.a,quote=None,to=None,revision=0)
        self.call(initial)
        for _ in range(3):
            self.finish()
        self.call(self.post(room=room,kind="swarm",to=self.c,quote=dict(turn=initial["requestId"],actor=self.b)))
        self.finish()
        self.finish()
        row = self.call(dict(room=room),"/handoffs")["rows"][0]
        self.assertEqual([p["actor"] for p in row["members"]],[self.c,self.b])
        self.assertTrue(all(p["received"] for p in row["members"]))
        self.assertIsNone(self.service._take())
        self.assertEqual(len(self.prompts),6)

    def test_final_budget_excludes_competing_suggestion(self):
        self.call(self.post(text="预算100元，请列分项。"))
        self.answer_text = "材料30元，手提袋70元。"
        self.finish()
        self.answer_text += "最终方案：书架20元，饮水80元。"
        self.finish()
        review,final = self.call(suffix="/"+self.room)["turns"][-1]["replies"]
        self.assertEqual(review["totals"]["calculation"],"30 + 70 = 100 元")
        self.assertEqual(final["text"],self.answer_text)
        self.assertEqual(final["totals"]["calculation"],"20 + 80 = 100 元")
        self.assertEqual(final["totals"]["scope"],"final")
        self.assertFalse(final["totals"]["attention"])
