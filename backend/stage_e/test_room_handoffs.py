"""Isolated owner partition and synthetic engine returns. Never launch a model."""
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import digest
from . import dialogue, dialogue_store as store, dialogue_inference as inference
from . import offline_inference as local, personal_space, room_handoffs as handoffs
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX


def uid():
    return str(uuid4())


class Handoffs(TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.host = personal_space.open_space(self.home, create=True)
        session = dialogue.opened(self.host)
        session.__enter__()
        self.addCleanup(session.__exit__, None, None, None)
        self.host.dialogue.start()
        self.profiles = self.host.dialogue.profiles()
        self.a, self.b, self.c = (bot_id(k) for k in ("muse", "hubu", "xingbu"))
        self.people = [self.a, self.b, self.c]
        self.room, self.kind = uid(), "group"
        self.calls = []
        self.enterContext(patch.object(local, "generate", side_effect=self.engine))

    def engine(self, root, req, **kwargs):
        self.calls.append(req["prompt"])
        return dict(raw='{"text":"同一条测试回复"}', engine=local.FINGERPRINT, request=digest(req),
                    counts=dict(prompt=70, completion=12, total=82), elapsedMs=10)

    def call(self, want=200, **body):
        status, value, kind = dispatch(self.host, PREFIX+"/dialogue/handoffs", {"room":self.room, **body})
        self.assertEqual((status,kind), (want,"json"), value.get("error"))
        self.assertIs(value["actionAllowed"], False)
        return value

    def member(self, actor, want=200, **body):
        status, value, kind = dispatch(self.host, PREFIX+"/dialogue/handoffs", {"actor":actor, **body})
        self.assertEqual((status,kind), (want,"json"), value.get("error"))
        if want==200:
            self.assertIs(value["actionAllowed"], False)
            self.assertEqual(value["actor"],actor)
        else:
            self.assertNotIn("rows",value)
        return value

    def add(self, mode, *, to=None, quote=None, complete=True, remaining=10, text="讨论事项"):
        key, connection = uid(), uid()
        with self.host.deliberations._db(write=True) as db:
            revision = (db.execute("SELECT revision FROM dialogue_rooms WHERE id=?", (self.room,)).fetchone() or (0,))[0]
            body = dict(room=self.room, requestId=key, revision=revision, kind=self.kind,
                        title="组内" if self.kind!="direct" else "", people=self.people, text=text,
                        mode=mode, to=to, quote=quote, connection=connection)
            if mode in ("relay","brief","each"):
                body["lead"] = store.room_lead(db,self.room,self.people)
            store.append(db,body,self.profiles,dict(model="测试",revision=connection,remaining=remaining),lambda *a:"")
        if complete:
            while self.finish(key):
                pass
        return key

    def finish(self,key):
        with self.host.deliberations._db(write=True) as db:
            row = db.execute("""SELECT w.job,w.profile,t.turn FROM dialogue_work w JOIN dialogue_turns t
                ON w.turn=t.id WHERE w.turn=? AND w.status='queued' ORDER BY w.job LIMIT 1""", (key,)).fetchone()
            if not row:
                return False
            job, profile, n = row
            person = loads(profile)
            context = dialogue._context(db,self.room,key,n,person,personal=True)
            result = inference.answer("isolated",fingerprint=local.FINGERPRINT,bot=person,current=lambda:True,
                                      preference="简短",**context)
            db.execute("UPDATE dialogue_work SET result=?,finished=?,status='answered' WHERE job=?",
                       (store.encode(result),store.now(),job))
        return True

    def test_relay_counts_actual_inputs_and_uses_only_existing_jobs(self):
        key = self.add("relay")
        row, = self.call()["rows"]
        first, second, last = row["members"]
        self.assertEqual([p["actor"] for p in row["members"]],self.people)
        self.assertIsNone(first["received"])
        self.assertEqual([p["actor"] for p in second["links"]],[self.a])
        self.assertEqual([p["actor"] for p in last["links"]],[self.a,self.b])
        self.assertEqual(sum(len(p["links"]) for p in row["members"] if p["received"]),3)
        self.assertTrue(all(p["assignment"] for p in row["members"]))
        self.assertEqual(len(self.calls),3)
        self.assertNotIn(self.room,str(self.calls))
        self.assertNotIn(key,str(self.calls))
        with self.host.deliberations._db() as db:
            self.assertEqual(store.usage(db,"测试",3)["remaining"],0)
            result = loads(db.execute("SELECT result FROM dialogue_work ORDER BY job DESC LIMIT 1").fetchone()[0])
            self.assertEqual(set(result["handoff"]),{"at","seal"})
            self.assertNotIn("测试回复",str(result["handoff"]))
        with self.assertRaises(store.Conflict):
            self.add("ask",to=self.b,quote=dict(turn=key,actor=self.a),remaining=0)
        self.assertEqual(len(self.calls),3)

    def test_swarm_summary_uses_frozen_lead_and_real_assignments(self):
        self.kind = "swarm"
        self.add("brief")
        row, = self.call()["rows"]
        people = row["members"]
        self.assertEqual([p["actor"] for p in people],[self.b,self.c,self.a])
        self.assertEqual([len(p["links"]) for p in people],[0,0,2])
        self.assertTrue(people[-1]["received"])
        with self.host.deliberations._db(write=True) as db:
            db.execute("INSERT INTO dialogue_board VALUES(?,?,?,?,?,?,?)",
                       (self.room,1,uid(),"-","lead",store.encode(dict(person=self.b)),store.now()))
        self.add("brief")
        new, earlier = self.call()["rows"]
        self.assertEqual(earlier,row)
        self.assertEqual(new["members"][-1]["actor"],self.b)
        self.assertEqual(len(self.calls),6)

    def test_user_quotation_delivers_only_to_other_member(self):
        key = self.add("ask",to=self.a)
        self.add("note",text="不要带入私有笔记")
        q = dict(turn=key,actor=self.a)
        self.add("ask",to=self.a,quote=q)
        self.add("ask",to=self.c,quote=dict(turn=key,actor="me"))
        self.assertEqual(self.call()["rows"],[])
        self.add("ask",to=self.b,quote=q)
        row, = self.call()["rows"]
        member, = row["members"]
        self.assertEqual(member["actor"], self.b)
        link, = member["links"]
        self.assertEqual((link["actor"],link["turn"]),(self.a,1))
        self.assertIn("同一条测试回复",link["preview"])
        self.assertTrue(member["received"])
        self.assertNotIn("私有笔记",str(self.calls))
        self.assertNotIn("私有笔记",str(row))
        self.add("named",to=[self.c,self.a],quote=q)
        new = self.call()["rows"][0]["members"]
        self.assertTrue(new[0]["received"])
        self.assertIsNone(new[1]["received"])
        self.assertEqual(new[1]["links"],[])

    def test_queued_cancelled_and_interrupted_are_not_receipts(self):
        key = self.add("relay",complete=False)
        self.assertTrue(self.finish(key))
        first, pending, waiting = self.call()["rows"][0]["members"]
        self.assertIsNone(first["received"])
        self.assertEqual(pending["state"],"queued")
        self.assertIsNone(pending["received"])
        self.assertIsNone(waiting["links"][1]["preview"])
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET status='running' WHERE actor=?",(self.b,))
            store.interrupt(db,key)
        first, failed, stopped = self.call()["rows"][0]["members"]
        self.assertEqual([failed["state"],stopped["state"]],["unknown","cancelled"])
        self.assertIsNone(failed["received"])
        self.assertIsNone(stopped["received"])
        self.assertEqual(len(self.calls),1)

    def test_return_draft_is_read_only_and_requires_current_confirmed_source(self):
        key = self.add("ask",to=self.a)
        reply = self.add("ask",to=self.b,quote=dict(turn=key,actor=self.a),complete=False)
        draft = dict(turn=2,actor=self.b,source=1,author=self.a)
        self.call(409,draft=draft,revision=2)
        self.assertTrue(self.finish(reply))
        result = self.call(draft=draft,revision=2)
        self.assertEqual(result["quote"],dict(turn=reply,actor=self.b,
            name=self.profiles[self.b]["name"],text="同一条测试回复"))
        self.assertEqual(result["draft"],draft)
        self.assertNotIn("seal",str(result))
        self.assertNotIn("returned",self.call()["rows"][0]["members"][0]["links"][0])
        for changes in (dict(turn=True),dict(author=self.b),dict(author=self.c),dict(actor=self.c),
                        dict(actor=[]),dict(source=2),dict(send=True),dict(source=0)):
            self.call(409,revision=2,draft={**draft,**changes})
        for changes in (dict(revision=1),dict(before=3),dict(revision=True),dict(send=True)):
            self.call(409,**{"draft":draft,"revision":2,**changes})
        for who in (self.a,self.b):
            with patch.object(self.host.dialogue,"profiles",return_value={
                    **self.profiles,who:dict(self.profiles[who],status="paused")}):
                self.call(409,draft=draft,revision=2)
        with self.host.deliberations._db(write=True) as db:
            db.execute("INSERT INTO dialogue_labels VALUES(?,1,'',0,1)",(self.room,))
        self.call(409,draft=draft,revision=2)
        self.assertEqual(len(self.calls),2)

    def test_return_requires_exact_reverse_quotation_and_independent_receipt_across_pages(self):
        original = self.add("ask",to=self.a)
        quote = dict(turn=original,actor=self.a)
        reply = self.add("ask",to=self.b,quote=quote)
        other = self.add("ask",to=self.b,quote=quote)
        back = dict(turn=reply,actor=self.b)
        self.add("ask",to=self.a,quote=dict(turn=other,actor=self.b))
        self.add("ask",to=self.c,quote=back)
        self.add("note",quote=back)
        self.add("each",quote=back)
        def link():
            return self.call(before=3)["rows"][0]["members"][0]["links"][0]
        self.assertNotIn("returned",link())
        last = self.add("ask",to=self.a,quote=back,complete=False)
        self.assertNotIn("returned",link())
        self.assertTrue(self.finish(last))
        receipt = link()["returned"]
        self.assertEqual((receipt["turn"],receipt["actor"],receipt["quote"]),(8,self.a,back))
        self.assertLessEqual(receipt["received"],receipt["at"])
        self.call(409,draft=dict(turn=2,actor=self.b,source=1,author=self.a),revision=8)
        with patch.object(handoffs,"_PAGE",1):
            self.assertEqual(link()["returned"],receipt)
        for key in (last,reply):
            with self.host.deliberations._db(write=True) as db:
                value, = db.execute("SELECT result FROM dialogue_work WHERE turn=?",(key,)).fetchone()
                db.execute("UPDATE dialogue_work SET result=json_remove(result,'$.handoff') WHERE turn=?",(key,))
            self.assertNotIn("returned",link())
            with self.host.deliberations._db(write=True) as db:
                db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",(value,key))

    def test_multiple_sources_are_distinct_and_revocation_withdraws_a_draft(self):
        key = self.add("relay")
        spec = dict(turn=1,actor=self.c,source=1,author=self.b)
        self.call(draft=spec,revision=1)
        self.add("ask",to=self.a,quote=dict(turn=key,actor=self.c))
        first, second = self.call()["rows"][-1]["members"][-1]["links"]
        self.assertIn("returned",first)
        self.assertNotIn("returned",second)
        draft = handoffs._draft
        def revoke(*args):
            result=draft(*args)
            (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
            return result
        with patch.object(handoffs,"_draft",side_effect=revoke):
            status, result, _ = dispatch(self.host, PREFIX+"/dialogue/handoffs",
                                         dict(room=self.room,draft=spec,revision=2))
        self.assertEqual(status,403)
        self.assertNotIn("quote",result)
        self.assertNotIn("rows",result)

    def test_no_replay_same_content_other_recipient_or_stale_request(self):
        original=self.add("ask",to=self.a)
        quote=dict(turn=original,actor=self.a)
        first=self.add("ask",to=self.b,quote=quote)
        later=self.add("ask",to=self.b,quote=quote)
        with self.host.deliberations._db(write=True) as db:
            old, = db.execute("SELECT result FROM dialogue_work WHERE turn=?",(first,)).fetchone()
            db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",(old,later))
        second, prior=self.call()["rows"]
        self.assertTrue(prior["members"][0]["received"])
        self.assertIsNone(second["members"][0]["received"])
        with self.host.deliberations._db(write=True) as db:
            bad = loads(old)
            bad["contextMeter"]["required"] = True
            db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",(store.encode(bad),first))
        self.assertIsNone(self.call()["rows"][-1]["members"][0]["received"])
        self.assertIsNone(self.member(self.a)["rows"][-1]["received"])
        with self.host.deliberations._db(write=True) as db:
            result = loads(old)
            result["request"]="0"*64
            db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",(store.encode(result),first))
            del result["handoff"]
            db.execute("UPDATE dialogue_work SET result=? WHERE turn=?",(store.encode(result),later))
        self.assertTrue(all(not r["members"][0]["received"] for r in self.call()["rows"]))

    def test_reject_tampering_wrong_scope_and_invalid_cursors(self):
        key = self.add("ask",to=self.a)
        self.add("ask",to=self.c,quote=dict(turn=key,actor=self.a))
        for arg in [dict(room=uid()),dict(before=True),dict(before=-1),dict(body="转发内容"),dict(op="send")]:
            self.call(409,**arg)
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_set(result,'$.text','已改变') WHERE turn=?",(key,))
        self.call(409)
        self.room, self.kind, self.people = uid(), "direct", [self.a]
        self.add("ask",to=self.a)
        self.call(409)

    def test_final_prompt_must_contain_exact_attribution(self):
        person=self.profiles[self.b]
        history=[dict(name="对方",text="原话",required=True,handoff=[self.room,uid(),uid(),self.a])]
        req=inference._request(local.FINGERPRINT,person,"讨论",history,"")
        self.assertTrue(handoffs.receipt(req,history,person))
        self.assertIsNone(handoffs.receipt(dict(req,prompt=req["prompt"].replace("原话","不同")),history,person))
        self.assertIsNone(handoffs.receipt(req,history,self.profiles[self.a]))
        self.assertIsNone(handoffs.receipt(req,[],person))

    def test_mixed_source_and_cursor_never_double_count(self):
        key = self.add("ask",to=self.a)
        q = dict(turn=key,actor=self.a)
        self.add("relay",quote=q)
        row, = self.call()["rows"]
        first, second, third = row["members"]
        self.assertIsNone(first["received"])
        self.assertEqual([l["turn"] for l in second["links"]],[2,1])
        self.assertEqual([l["turn"] for l in third["links"]],[2,2,1])
        self.assertTrue(second["received"] and third["received"])
        for _ in range(10):
            self.add("ask",to=self.b,quote=q)
        latest = self.call()
        self.assertEqual([r["turn"] for r in latest["rows"]],list(range(12,2,-1)))
        self.assertEqual(latest["next"],3)
        older=self.call(before=latest["next"])
        self.assertEqual(older["rows"],[row])
        self.assertIsNone(older["next"])

    def test_member_across_rooms_uses_original_evidence_not_names(self):
        for mid in self.people:
            self.profiles[mid] = dict(self.profiles[mid], name="同名成员")
        origin = self.room
        key = self.add("ask",to=self.a,text="不带出话题原文")
        self.add("ask",to=self.b,quote=dict(turn=key,actor=self.a))
        self.add("note",text="私有笔记")
        original, = self.call()["rows"]
        self.room, self.kind = uid(), "swarm"
        self.add("brief")
        summary = self.call()["rows"][0]["members"][-1]
        outgoing, incoming = self.member(self.b)["rows"]
        self.assertEqual((outgoing["room"],outgoing["turn"],outgoing["actor"]),(self.room,1,self.a))
        self.assertEqual([l["actor"] for l in outgoing["links"]],[self.b])
        self.assertEqual(outgoing["received"],summary["received"])
        self.assertEqual((incoming["room"],incoming["turn"],incoming["actor"]),(origin,2,self.b))
        self.assertEqual(incoming["started"],original["at"])
        dest = original["members"][0]
        self.assertEqual((incoming["received"],incoming["at"]),(dest["received"],dest["at"]))
        self.assertEqual(incoming["links"],[dict(turn=1,actor=self.a,name="同名成员",at=dest["links"][0]["at"])])
        self.assertEqual(len(self.member(self.a)["rows"][0]["links"]),2)
        self.assertEqual(len(self.member(self.c)["rows"]),1)
        for private in ("话题原文","测试回复","私有笔记","assignment","seal","purpose",key):
            self.assertNotIn(private,str([outgoing,incoming]))
        self.assertEqual(len(self.calls),5)

    def test_member_scan_budget_and_job_cursor_even_with_empty_pages(self):
        self.add("relay")
        full = self.member(self.a)["rows"]
        self.assertEqual(len(full),2)
        self.room,self.kind,self.people = uid(),"direct",[self.a]
        for _ in range(2):
            self.add("ask",to=self.a)
        with patch.object(handoffs,"_SCAN",2), patch.object(handoffs,"_PAGE",1), \
                patch.object(handoffs,"_member_turn",wraps=handoffs._member_turn) as scan:
            sparse = self.member(self.a)
            self.assertEqual(sparse["rows"],[])
            self.assertEqual(scan.call_count,2)
            first = self.member(self.a,before=sparse["next"])
            last = self.member(self.a,before=first["next"])
            self.assertEqual(first["rows"]+last["rows"],full)
            # First respondent has no source. Only the next scan can know this.
            tail = self.member(self.a,before=last["next"])
            self.assertEqual((tail["rows"],tail["next"]),([],None))

    def test_member_requires_complete_receipt_for_full_group_and_rejects_foreign_source(self):
        key = self.add("relay",complete=False)
        waiting = self.member(self.a)["rows"][0]
        self.assertIsNone(waiting["links"][0]["at"])
        self.assertIsNone(waiting["received"])
        while self.finish(key):
            pass
        self.assertTrue(self.member(self.a)["rows"][0]["received"])
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_set(result,'$.text','改动') WHERE actor=?",(self.b,))
        # A different member's missing evidence invalidates the recipient's entire receipt.
        last, second = self.member(self.a)["rows"]
        self.assertIsNone(last["received"])
        self.assertTrue(second["received"])
        self.room = uid()
        source = self.add("ask",to=self.a)
        target = self.add("ask",to=self.b,quote=dict(turn=source,actor=self.a))
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_turns SET quote=json_set(quote,'$.turn',?) WHERE id=?",(key,target))
        self.member(self.a,409)

    def test_member_excludes_linked_and_other_groups_and_requires_current_grant(self):
        self.add("relay")
        with self.host.deliberations._db(write=True) as db:
            db.execute("INSERT INTO dialogue_links VALUES(?,?,?)",(self.room,uid(),self.a))
        self.room,self.people = uid(),[self.b,self.c]
        self.add("relay")
        self.assertEqual(self.member(self.a)["rows"],[])
        self.assertEqual([r["room"] for r in self.member(self.b)["rows"]],[self.room])
        for arg in (dict(room=self.room),dict(before=True),dict(before=-1),dict(before=2**53),dict(op="send")):
            self.member(self.b,409,**arg)
        for invalid in ("me","",None,[],uid()):
            self.member(invalid,409)
        with patch.object(self.host,"personal_space",False):
            self.member(self.b,403)
        read = handoffs._member_turn
        def revoke(*args):
            result=read(*args)
            (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
            return result
        with patch.object(handoffs,"_member_turn",side_effect=revoke):
            self.member(self.b,403)
        self.member(self.b,403)
