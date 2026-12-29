"""Real owner scopes and SQL, no inference substitute or synthetic receipt."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from . import dialogue, dialogue_store, personal_space
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX


def new(**changes):
    data = dict(requestId=str(uuid4()), room=str(uuid4()), kind="direct", title="",
                people=[bot_id("muse")], revision=0, mode="note", text="先记在这里", to=None, quote=None)
    return {**data, **changes}


class Conversations(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.open(True)

    def open(self, create=False):
        self.host = personal_space.open_space(self.home, create=create)
        session = dialogue.opened(self.host)
        session.__enter__()
        self.addCleanup(session.__exit__, None, None, None)

    def call(self, data=None, suffix="", want=200):
        status, payload, kind = dispatch(self.host, PREFIX+"/dialogue"+suffix, data)
        self.assertEqual((status, kind), (want, "json"), payload)
        return payload

    def test_restart_replay_cross_scope_and_quote(self):
        data = new()
        self.call(data)
        self.host.dialogue.close()
        self.open()
        replay = self.call(data)
        self.assertEqual(len(replay["turns"]), 1)
        self.assertEqual(replay["usage"]["used"], 0)
        self.assertFalse(replay["actionAllowed"])
        self.call(dict(data, text="不同的命令"), want=409)
        quote = dict(turn=data["requestId"], actor="me")
        self.call(new(quote=quote), want=409)
        other = new(room=data["room"], revision=1, quote=quote)
        result = self.call(other)
        self.assertEqual(result["turns"][-1]["quote"]["text"], data["text"])
        self.assertFalse(result["turns"][-1]["replies"])
        self.assertEqual(len(self.call(suffix="/"+data["room"]+"/2")["turns"]), 1)
        self.call(new(room=data["room"], revision=2, people=[bot_id("hubu")]), want=409)
        self.assertFalse(self.host.workbench.list_goals())
        with TemporaryDirectory() as root:
            self.home = Path(root)
            self.open(True)
            self.assertFalse(self.call()["rooms"])
            self.assertFalse(self.call(suffix="/"+data["room"])["turns"])
            self.call(new(quote=quote), want=409)

    def test_one_authorized_view_returns_only_requested_transcript(self):
        first, second = new(), new(text="只在第二个话题")
        for message in (first,second):
            self.call(message)
        data = self.call(suffix="/view/"+first["room"])
        self.assertEqual(len(data["rooms"]),2)
        self.assertEqual([t["id"] for t in data["turns"]], [first["requestId"]])
        self.assertEqual(data["usage"]["used"], 0)
        self.assertFalse(self.call(suffix="/view/"+new()["room"])["turns"])
        self.call(suffix="/view/invalid", want=409)
        self.call(first, suffix="/view/"+first["room"], want=409)

    def test_search_literal_full_history_and_space_boundary(self):
        doc = new(text="登记：A B%_ 报价单")
        self.call(doc)
        for i in range(1,18):
            self.call(new(room=doc["room"],revision=i,text="货物"+str(i)+"报价单"))
        self.call(new(text="另一个话题的报价单"))
        payload = {"query":"报 价单", "room":doc["room"]}
        recent = self.call(payload,"/search")
        self.assertEqual([hit["turn"] for hit in recent["hits"]],list(range(18,2,-1)))
        self.assertFalse(recent["actionAllowed"])
        more = self.call(dict(payload,before=recent["next"]),"/search")
        self.assertEqual([hit["turn"] for hit in more["hits"]],[2,1])
        self.assertIsNone(more["next"])
        self.assertEqual(self.call({"query":"ab%_"},"/search")["hits"][0]["author"],"我")
        self.assertFalse(self.call({"query":"b__"},"/search")["hits"])
        for bad in ({"query":" "},{"query":"a","before":True},{"query":"b","other":1},
                    {"query":"b","room":"no"},{"query":"b"*97}):
            self.call(bad,"/search",409)
        with TemporaryDirectory() as root:
            self.home = Path(root)
            self.open(True)
            self.assertFalse(self.call({"query":"报价"},"/search")["hits"])

    def test_group_survives_restart_without_speaking_or_spending(self):
        group = {"room":str(uuid4()),"title":"创意组","people":[bot_id("muse"),bot_id("hubu")]}
        for bad in (dict(group,people=[bot_id("muse")]),dict(group,people=[bot_id("muse")]*2),
                    dict(group,title=""),dict(group,people=[bot_id("muse"),"x"]),dict(group,text="指示")):
            self.call(bad,"/group",409)
        data = self.call(group,"/group")
        self.assertEqual(data["rooms"][0]["revision"],0)
        self.assertEqual(data["usage"]["used"],0)
        self.host.dialogue.close()
        self.open()
        self.assertEqual(self.call()["rooms"],data["rooms"])
        self.assertFalse(self.call(suffix="/"+group["room"])["turns"])
        self.call(dict(group,title="改名"),"/group",409)
        self.call(new(kind="group",**group))
        again = self.call(group,"/group")
        self.assertEqual(again["rooms"][0]["revision"],1)
        self.assertEqual(len(again["rooms"]),1)
        self.assertEqual(again["usage"]["reserved"],0)

    def test_department_shortcuts_are_owner_local_and_cannot_merge_by_title(self):
        status,directory,_=dispatch(self.host,PREFIX+"/directory",None)
        self.assertEqual(status,200)
        groups=directory["groups"]
        self.assertEqual(len(groups),7)
        self.assertEqual({person for g in groups for person in g["people"]},{b["id"] for b in directory["bots"]})
        self.assertTrue(all(1<len(g["people"])<=6 for g in groups))
        self.assertFalse(self.call()["rooms"])
        team=next(g for g in groups if g["title"]=="工部建设群")
        binding=dict(groupKey=team["groupKey"],people=team["people"])
        for bad in (dict(binding,people=team["people"][::-1]),dict(binding,groupKey="unknown"),
                    dict(binding,room=str(uuid4())),dict(binding,title=team["title"])):
            self.call(bad,"/group",409)
        custom=dict(room=str(uuid4()),title=team["title"],people=team["people"])
        self.call(custom,"/group")
        self.call(new(kind="group",text="私人讨论",**custom))
        with ThreadPoolExecutor(2) as pool:
            answers=list(pool.map(lambda _:self.call(binding,"/group"),range(2)))
        one=answers[0]["rooms"]
        self.assertEqual(len(one),2)
        self.assertEqual(answers[1]["rooms"],one)
        chosen=next(r for r in one if r.get("groupKey")==team["groupKey"])
        self.assertNotEqual(custom["room"],chosen["id"])
        self.assertFalse(self.call(suffix="/"+chosen["id"])["turns"])
        self.assertEqual(self.call()["usage"]["used"],0)
        self.host.dialogue.close()
        self.open()
        self.assertEqual(self.call(binding,"/group")["rooms"],one)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(binding,"/group",403)
        self.host.dialogue.close()
        with TemporaryDirectory() as other:
            self.home=Path(other)
            self.open(True)
            again=self.call(binding,"/group")["rooms"]
            self.assertEqual(len(again),1)
            self.assertNotEqual(again[0]["id"],chosen["id"])

    def test_lookup_bears_no_member_signature(self):
        result = self.call(new(mode="lookup", text="成员职责"))
        turn = result["turns"][0]
        self.assertIn("Muse", turn["record"])
        self.assertEqual(turn["replies"], [])
        self.assertFalse(result["actionAllowed"])
        self.assertEqual(result["usage"]["used"], 0)

    def test_refusals_and_withdrawal(self):
        self.call({"goal":"g-1234567890","actor":bot_id("muse")},"/work",403)
        self.call(new(mode="ask", to=bot_id("muse")), want=409)
        self.call(new(people=["not-a-member"]), want=409)
        self.call(new(people=[bot_id("muse")]*2, kind="group", title="组"), want=409)
        self.call(new(mode="lookup", text="执行我的目标"), want=409)
        self.call(new(actionAllowed=True), want=409)
        self.call(new(revision=False), want=409)
        self.call(new(text="  "), want=409)
        self.assertFalse(self.call()["rooms"])
        self.call(new())
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(want=403)
        self.call(new(), want=403)

    def test_concurrent_posts_consume_only_one_revision(self):
        data = new()
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(self.call, [data]*4))
            self.assertTrue(all(len(r["turns"]) == 1 for r in results))
            def send(_):
                return dispatch(self.host, PREFIX+"/dialogue", new(room=data["room"], revision=1))[0]
            self.assertEqual(sorted(pool.map(send, range(4))), [200,409,409,409])
        self.assertEqual(self.call()["rooms"][0]["revision"], 2)

    def test_request_status_outlives_page_and_is_private(self):
        data = new()
        url = "/request/" + data["requestId"]
        self.assertIsNone(self.call(suffix=url)["room"])
        self.call(data)
        for revision in range(1,42):
            self.call(new(room=data["room"],revision=revision))
        self.assertNotIn(data["requestId"], [t["id"] for t in self.call(suffix="/"+data["room"])["turns"]])
        self.assertEqual(self.call(suffix=url), dict(actionAllowed=False,version=1,room=data["room"],turn=1))

    def test_reconcile_serializes_against_late_arrival(self):
        first, late = new(), new()
        self.call(first)
        for message, expected in ((first, True), (late, False)):
            for _ in range(2):
                got = self.call({k:message[k] for k in ("requestId","room")}, "/resolve")
                self.assertIs(got["registered"], expected)
        self.call(late, want=409)
        self.assertEqual(len(self.call()["rooms"]), 1)

    def test_only_named_members_reserve_and_active_room_cannot_be_hidden(self):
        self.call()
        service=self.host.dialogue
        group=[bot_id(x) for x in ("muse","hubu","taizi")]
        pair=group[1:]
        request=new(kind="group",people=group,title="讨论预算",mode="named",to=pair,connection=service.revision)
        profiles=service.profiles()
        with self.host.deliberations._db(write=True) as db:
            def submit(targets,remaining=2):
                budget=dict(model="reservation-only",revision=service.revision,remaining=remaining)
                return dialogue_store.append(db,dict(request,to=targets),profiles,budget,dialogue.describe)
            for invalid in (None,group[0],[],pair[:1],pair*2,group+[bot_id("menxia")],
                            [group[0],bot_id("menxia")],[group[0]]*2, [group[0],[]]):
                with self.assertRaises(dialogue_store.Conflict):
                    submit(invalid)
            with self.assertRaises(dialogue_store.Conflict):
                submit(pair,1)
            self.assertFalse(list(dialogue_store.listing(db)))
            self.assertTrue(submit(pair))
            self.assertFalse(submit(pair))
            with self.assertRaises(dialogue_store.Conflict):
                dialogue_store.organize(db,dict(room=request["room"],revision=1,labelVersion=0,
                                                alias="",pinned=False,archived=True))
        reply=self.call()
        self.assertEqual(reply["usage"]["reserved"],2)
        self.assertEqual([item["actor"] for item in reply["rooms"][0]["jobs"]],pair)
        self.call(dict(requestId=request["requestId"]),"/stop")
        self.assertEqual(self.call()["usage"]["reserved"],0)

    def test_labels_are_reversible_without_mutating_history_or_original_members(self):
        message = new()
        first = self.call(message)
        room = first["rooms"][0]
        change = dict(room=room["id"],revision=1,labelVersion=0,alias="读书计划",pinned=True,archived=False)
        pinned = self.call(change,"/organize")["rooms"][0]
        self.assertEqual((pinned["alias"],pinned["labelVersion"],pinned["pinned"]),("读书计划",1,True))
        self.assertEqual(self.call(change,"/organize")["rooms"],[pinned])
        for fields in (dict(revision=0),dict(labelVersion=0,alias="改名"),dict(alias="两\n行"),dict(pinned=1),
                       dict(archived=True),dict(people=[bot_id("hubu")]),dict(alias="甲"*57)):
            self.call({**change,**fields},"/organize",409)
        hidden = dict(change,pinned=False,archived=True,labelVersion=1)
        stored = self.call(hidden,"/organize")["rooms"][0]
        self.assertTrue(stored["archived"])
        self.host.dialogue.close()
        self.open()
        self.assertEqual(self.call()["rooms"],[stored])
        self.assertEqual(self.call(message)["turns"],first["turns"])
        later = new(room=message["room"],revision=1,text="继续")
        self.call(later,want=409)
        self.call(dict(hidden,alias="",archived=False,labelVersion=2),"/organize")
        after=self.call(later)
        self.assertEqual(after["turns"][:1],first["turns"])
        self.assertEqual(after["rooms"][0]["people"],room["people"])
        self.assertEqual(after["usage"]["used"],0)

    def test_skill_index_is_metadata_only_and_respects_discussion_scope(self):
        entries = self.call(suffix="/skills")["entries"]
        self.assertEqual(len(entries), len({e["key"] for e in entries}))
        self.assertTrue(all(set(e)=={"source","actors","key","description"} for e in entries))
        ledger = next(row for row in entries if row["key"]=="hubu-ledger")
        self.assertEqual(ledger["actors"],[bot_id("hubu")])
        self.call(dict(key="hubu-ledger"),"/skills",409)
        self.assertFalse(self.call()["rooms"])
        self.assertFalse(self.call()["usage"]["used"])
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(suffix="/skills",want=403)

    def test_consulting_seven_public_founders_never_appoints_them(self):
        from .roster import project_members
        roster=project_members(self.host,directory=True)
        self.assertEqual((len(roster["bots"]),len(roster["seats"])),(14,7))
        for seat in roster["seats"]:
            record=self.call(new(people=[seat["founder"]], mode="lookup", text="成员职责"))
            self.assertIn(seat["purpose"],record["turns"][-1]["record"])
            self.assertFalse(record["actionAllowed"])
            self.assertEqual(record["usage"]["used"],0)
            self.call(new(people=[seat["id"]]),want=409)
        self.call(new(people=[roster["operators"][0]["id"]]),want=409)
        self.assertEqual(project_members(self.host,directory=True), roster)
        self.host.dialogue.close()
        self.open()
        self.assertEqual({r["people"][0] for r in self.call()["rooms"]},{s["founder"] for s in roster["seats"]})

    def test_explicit_quote_carries_final_constraint(self):
        message=new(text="书"*1179 + "只做比较，不能采购，上限 500 元。")
        self.call(message)
        record=new(room=message["room"], revision=1, quote=dict(turn=message["requestId"],actor="me"))
        result=self.call(record)
        self.assertEqual(result["turns"][-1]["quote"]["text"],message["text"])

    def test_grant_replacement_cannot_charge_earlier_request(self):
        self.call()
        service=self.host.dialogue
        first=new(mode="ask",to=bot_id("muse"),connection=service.revision)
        second=new(mode="ask",to=bot_id("muse"),connection=str(uuid4()))
        with self.host.deliberations._db(write=True) as db:
            profiles=service.profiles()
            def register(post, connection):
                scope=dialogue_store.usage(db,"reservation-only",2)
                return dialogue_store.append(db,post,profiles,dict(scope,revision=connection),dialogue.describe)
            self.assertTrue(register(first,first["connection"]))
            self.assertFalse(register(first,second["connection"]))
            for late in (dict(first,requestId=str(uuid4()),room=str(uuid4())),new(mode="ask",to=bot_id("muse"))):
                with self.assertRaises(dialogue_store.Conflict):
                    register(late,second["connection"])
            self.assertEqual(dialogue_store.usage(db,None,2)["reserved"],1)
            self.assertTrue(register(second,second["connection"]))

    def test_home_shows_only_pending_totals_and_tracks_owner_settlement(self):
        def attention():
            return self.call(suffix="/attention")
        self.assertEqual(attention(), dict(version=1,actionAllowed=False,context=0,channels=0,
                                           incidents=0,linked=False,partial=False))
        service=self.host.dialogue
        data=new(kind="swarm", title="本人独有讨论", people=[bot_id("muse"),bot_id("hubu")], mode="brief")
        with self.host.deliberations._db(write=True) as db:
            budget=dialogue_store.usage(db,"reservation-only",2)
            data["connection"]=budget["revision"]=service.revision
            dialogue_store.append(db,data,service.profiles(),budget,dialogue.describe)
        self.assertIsNotNone(service._take())
        self.call(dict(requestId=data["requestId"]),suffix="/stop")
        self.assertEqual(attention()["incidents"],2)
        page=self.call(dict(op="list"),suffix="/incidents")
        self.assertEqual(len(page["rows"]),2)
        self.assertNotIn("本人独有讨论",str(attention()))
        marker=self.home/"desk"/"DELIBERATIONS_REVOKED"
        marker.touch()
        self.call(suffix="/attention",want=403)
        marker.unlink()
        self.assertEqual(attention()["incidents"],2)
        self.assertNotEqual(service.revision,data["connection"])
        row=page["rows"][0]
        settle=dict(op="settle",room=row["room"],job=row["job"],proof=row["proof"],
                    session=page["session"],decision="no_retry")
        self.call(settle,suffix="/incidents",want=409)
        fresh=self.call(dict(op="list"),suffix="/incidents")
        self.call(dict(settle,session=fresh["session"],proof=fresh["rows"][0]["proof"]),suffix="/incidents")
        self.assertEqual(attention()["incidents"],1)

    def test_restored_grant_cannot_resume_interrupted_queue(self):
        self.call()
        service = self.host.dialogue
        data = new(kind="swarm", title="讨论", people=[bot_id("muse"),bot_id("hubu")], mode="brief")
        with self.host.deliberations._db(write=True) as db:
            budget = dialogue_store.usage(db,"reservation-only",2)
            data["connection"] = budget["revision"] = service.revision
            dialogue_store.append(db, data, service.profiles(), budget, dialogue.describe)
        self.assertIsNotNone(service._take())
        marker = self.home/"desk"/"DELIBERATIONS_REVOKED"
        marker.touch()
        self.call(want=403)
        marker.unlink()
        self.assertIsNone(service._take())
        stats = self.call()["usage"]
        self.assertEqual((stats["unknown"],stats["reserved"],stats["running"]),(1,0,0))

    def test_all_or_none_reservation_and_orphan_recovery(self):
        # Exercise just the journal protocol. No engine starts and no inference is claimed.
        self.call()
        data = new(kind="swarm", title="开店", people=[bot_id("muse"),bot_id("hubu")], mode="brief")
        profiles = self.host.dialogue.profiles()
        data["connection"] = self.host.dialogue.revision
        with self.host.deliberations._db(write=True) as db:
            def register(body, limit):
                budget = dialogue_store.usage(db, "reservation-only", limit)
                budget["revision"] = self.host.dialogue.revision
                return dialogue_store.append(db, body, profiles, budget, dialogue.describe)
            with self.assertRaises(dialogue_store.Conflict):
                register(data, 1)
            self.assertTrue(register(data, 2))
            self.assertFalse(register(data, 2))
            self.assertEqual(dialogue_store.usage(db, None, 2)["reserved"], 2)
            self.assertEqual(dialogue_store.replies(db,data["requestId"])[0]["actor"], bot_id("hubu"))
            db.execute("UPDATE dialogue_work SET status='running' WHERE actor=?", (bot_id("hubu"),))
        self.host.dialogue.close()
        self.open()
        status = self.call()["usage"]
        self.assertEqual((status["reserved"], status["unknown"], status["used"]), (0,1,1))
        self.assertEqual([job["state"] for job in self.call()["rooms"][0]["jobs"]], ["unknown","cancelled"])

    def test_quoted_reply_has_one_copy_but_does_not_hide_a_second_opinion(self):
        from unittest.mock import patch
        # Pure context assembly fixture. No model, stored receipt or grant.
        prior = dict(id="one", text="开始时间？", replies=[
            dict(actor=author, name=author, text="周一", state="answered") for author in ("甲", "乙")])
        message = dict(id="two", text="为什么？", mode="ask",
                       quote=dict(actor="甲", name="甲", text="周一", turn="one"))
        with patch.object(dialogue_store, "turns", return_value=[prior, message]):
            history=dialogue._context(None, "room", "two", 2, {})["history"]
        self.assertEqual([h["name"] for h in history], ["我", "乙", "甲"])
        self.assertTrue(history[-1]["required"])

    def test_group_consultation_uses_current_lead_and_only_selected_specialists(self):
        owner, writer, money = [bot_id(s) for s in ("muse","libu-li2","hubu")]
        members=[owner,writer,money]
        group=new(kind="group",title="周末书房",people=members)
        self.call(group)
        service=self.host.dialogue
        self.call(dict(room=group["room"],revision=1,requestId=str(uuid4()),boardVersion=0,
                       change=dict(type="lead",person=writer)),"/board")
        plan=new(kind="group",title=group["title"],room=group["room"],revision=1,people=members,
                 mode="brief",lead=writer,to=[money],text="再核对预算",connection=service.revision)
        with self.host.deliberations._db(write=True) as db:
            profiles=service.profiles()
            budget=dict(dialogue_store.usage(db,"reservation-only",2),revision=service.revision)
            def send(request, cap=budget):
                return dialogue_store.append(db,request,profiles,cap,dialogue.describe)
            for invalid in (dict(to=None),dict(to=[]),dict(to=[writer]),dict(to=[money,money]),
                            dict(to=[bot_id("menxia")]),dict(lead=owner),dict(connection=str(uuid4())),
                            dict(kind="swarm"),dict(room=str(uuid4()),revision=0)):
                with self.assertRaises(dialogue_store.Conflict):
                    send(dict(plan,**invalid))
            with self.assertRaises(dialogue_store.Conflict):
                send(dict(plan,to=[owner,money]))
            with self.assertRaises(dialogue_store.Conflict):
                send(plan,dict(budget,remaining=1))
            self.assertTrue(send(plan))
            self.assertFalse(send(plan))
            self.assertEqual([a for a, in db.execute("SELECT actor FROM dialogue_work ORDER BY job")],
                             [money,writer])
            self.assertEqual(dialogue_store.usage(db,"reservation-only",2)["remaining"],0)
            current=dialogue._context(db,group["room"],plan["requestId"],2,profiles[money])
            self.assertTrue(current["assignment"])
            with self.assertRaises(dialogue_store.Conflict):
                dialogue._context(db,group["room"],plan["requestId"],2,profiles[writer])
            with self.assertRaises(dialogue_store.Conflict):
                send(dict(plan,to=[owner]))

    def test_named_members_receive_different_remits_without_sharing_answers(self):
        self.call()
        owner, writer, researcher = [bot_id(s) for s in ("muse","libu-li2","bingbu-1")]
        service = self.host.dialogue
        request = new(kind="group",title="试一试",people=[owner,writer,researcher],
                      mode="named",to=[writer,researcher],text="各提一句，不超过12字",connection=service.revision)
        with self.host.deliberations._db(write=True) as db:
            profiles = service.profiles()
            budget = dict(dialogue_store.usage(db,"reservation-only",2), revision=service.revision)
            dialogue_store.append(db,request,profiles,budget,dialogue.describe)
            args = (db,request["room"],request["requestId"],1)
            a,b = [dialogue._context(*args,profiles[key]) for key in (writer,researcher)]
            self.assertIn("文案",a["assignment"])
            self.assertIn("调查",b["assignment"])
            self.assertEqual(a["history"],b["history"])
            self.assertFalse(a["history"])
            self.assertEqual([r["actor"] for r in dialogue_store.replies(db,request["requestId"])],[writer,researcher])
            self.assertEqual(dialogue_store.usage(db,None,2)["reserved"],2)
            dialogue_store.interrupt(db)

    def test_repeated_or_overlong_wording_gets_a_hint_not_a_second_call(self):
        from .dialogue_roles import follow_up
        text="旧书摊可设主题展区，提升吸引力。"
        lines = [dict(text=text, name=name, state="answered") for name in ("礼部","兵部一席")]
        lines.append(dict(name="太子",state="cancelled"))
        follow_up("请各自给一句不超12字的建议。", lines)
        self.assertEqual(lines[1]["sameAs"],"礼部")
        self.assertIn("12 字",lines[0]["overLength"])
        self.assertEqual(lines[1]["text"],text)
        self.assertNotIn("overLength",lines[2])

    def test_bookmarks_are_private_idempotent_and_reversible(self):
        data = new(text="只放在这个话题里的字")
        self.call(data)
        mark = dict(room=data["room"],turn=data["requestId"],actor="me",saved=True,rating="",version=0)
        def marks(**changes):
            return self.call({**mark,**changes},suffix="/marks")
        ref = marks()["mark"]
        self.assertEqual(ref, marks()["mark"])
        self.assertEqual(ref["version"],1)
        for malformed in [dict(actor=bot_id("muse")),dict(rating="useful"),dict(actor="other"),
                          dict(saved=1),dict(saved=False),dict(room=str(uuid4())),dict(version=True),
                          dict(turn=str(uuid4())),dict(approve=True)]:
            self.call({**mark,**malformed},suffix="/marks",want=409)
        self.host.dialogue.close()
        self.open()
        listing=self.call({"filter":"saved"},suffix="/marks")
        self.assertEqual(listing["counts"],dict(all=1,saved=1,useful=0,check=0))
        self.assertEqual(listing["rows"][0]["excerpt"],data["text"])
        self.assertFalse(self.call({"filter":"check"},suffix="/marks")["rows"])
        self.assertEqual(self.call(suffix="/"+data["room"])["turns"][0]["marks"]["me"],ref)
        with self.host.deliberations._db() as db:
            self.assertNotIn("marks",dialogue_store.turns(db,data["room"],include_marks=False)[0])
        current=marks(version=1,saved=False)["mark"]
        self.assertEqual(current,dict(saved=False,rating="",version=2))
        self.assertFalse(self.call({},suffix="/marks")["rows"])
        self.call(mark,suffix="/marks",want=409)
        self.assertEqual(self.call()["usage"]["used"],0)
        self.assertFalse(self.host.workbench.list_goals())

    def test_user_edited_offshoot_is_a_link_not_history_or_authority(self):
        source=new(kind="group",title="想一想",people=[bot_id("muse"),bot_id("hubu")],text="原本的长句")
        self.call(source)
        origin=dict(room=source["room"],turn=1,actor="me")
        draft=new(origin=origin,text="只想跟你另聊这一点")
        for malformed in [dict(people=[bot_id("hubu")]), dict(kind="group",title="转到群里",people=source["people"]),
                          dict(origin=dict(origin,actor=bot_id("hubu"))),dict(origin=dict(origin,turn=2)),
                          dict(origin=dict(origin,room=str(uuid4()))),dict(origin=dict(origin,turn=True)),
                          dict(room=source["room"],revision=1),dict(mode="lookup",text="成员职责")]:
            self.call({**draft,**malformed},want=409)
        self.call(draft)
        repeat=self.call(draft)
        item,=repeat["turns"]
        self.assertEqual(item["origin"],origin)
        self.assertIsNone(item["quote"])
        self.assertEqual(item["text"],draft["text"])
        self.assertEqual(len(repeat["rooms"]),2)
        self.assertEqual([row["id"] for row in repeat["rooms"] if row.get("branch")],[draft["room"]])
        self.assertTrue(all("origin" not in row for row in repeat["rooms"]))
        with self.host.deliberations._db() as db:
            current=dialogue_store.turns(db,draft["room"],include_marks=False)[0]
            self.assertNotIn("origin",current)
            self.assertNotIn(source["text"],str(current))
        self.host.dialogue.close()
        self.open()
        state=self.call(suffix="/"+draft["room"])
        self.assertEqual(state["turns"][0]["origin"],origin)
        self.assertEqual(state["usage"]["used"],0)
        self.call(new(room=draft["room"],revision=1,origin=origin),want=409)

    def test_offline_swarm_plan_cannot_run_or_consume_calls(self):
        request = new(people=[bot_id("muse"),bot_id("libu-li2")],kind="swarm",
                      title="先记下分工",text="请讨论怎么写",planOnly=True)
        for overrides in ({"planOnly":1},{"planOnly":False},{"kind":"group"},{"mode":"brief"},
                          {"connection":str(uuid4())},{"mode":"ask","to":bot_id("muse")}):
            self.call({**request,**overrides},want=409)
        self.call(request)
        self.host.dialogue.close()
        self.open()
        state=self.call(request)
        self.assertEqual(state["rooms"][0]["plan"],request["text"])
        self.assertFalse(state["turns"][0]["replies"])
        self.assertFalse(self.host.workbench.list_goals())
        self.call({**request,"requestId":str(uuid4()),"revision":1},want=409)
        start={k:v for k,v in request.items() if k!="planOnly"}
        start.update(requestId=str(uuid4()),revision=1,mode="brief",connection=self.host.dialogue.revision)
        self.call(start,want=409)
        usage=self.call()["usage"]
        self.assertEqual((usage["used"],usage["reserved"]),(0,0))
        with self.host.deliberations._db(write=True) as db:
            profiles=self.host.dialogue.profiles()
            scope=dict(dialogue_store.usage(db,"reservation-only",2),revision=start["connection"])
            dialogue_store.append(db,start,profiles,scope,dialogue.describe)
            self.assertIsNone(next(dialogue_store.listing(db))["plan"])
            dialogue_store.interrupt(db)

    def board_change(self, room, n, **change):
        token = str(uuid4())
        self.call(dict(room=room,revision=1,boardVersion=n,requestId=token,change=change),"/board")
        return token

    def test_board_overview_current_assignments_only(self):
        muse,writer = bot_id("muse"),bot_id("libu-li2")
        first = new(kind="group",title="旧书会",people=[muse,writer])
        second = new(text="私聊笔记")
        self.call(first)
        self.call(second)
        a,b = first["room"],second["room"]
        key = self.board_change(a,0,type="todo",text="原待办",person=muse,
                                source=dict(turn=first["requestId"],actor="me"))
        other = self.board_change(b,0,type="todo",text="未分配",person=None,source=None)
        self.board_change(a,1,type="edit",key=key,person=writer,text="改"*501)
        self.board_change(a,2,type="memory",text="话题约定")
        self.call(dict(room=a,revision=1,alias="",archived=True,pinned=False,labelVersion=0),"/organize")
        self.call(new(room=b,revision=1))
        query = dict(overview=True)
        hint = self.host.deliberations.revision_hint
        page = self.call(query,"/board")
        self.assertIs(hint,self.host.deliberations.revision_hint)
        top,bottom = page["rows"]
        self.assertEqual(top,dict(room=a,key=key,person=writer,text="改"*500,at=top["at"],
                                  archived=True,revision=1,boardVersion=3))
        self.assertEqual(bottom,dict(room=b,key=other,person=None,text="未分配",at=bottom["at"],
                                     archived=False,revision=2,boardVersion=1))
        self.assertEqual(page,dict(version=1,actionAllowed=False,total=2,rows=[top,bottom],next=None))
        for person,rows in [(None,[bottom]),(writer,[top]),(muse,[]),("mem_"+"f"*32,[])]:
            self.assertEqual(self.call(dict(query,person=person),"/board"),dict(page,total=len(rows),rows=rows))
        with TemporaryDirectory() as root:
            self.home = Path(root)
            self.open(True)
            self.assertEqual(self.call(query,"/board"),dict(page,total=0,rows=[]))

    def test_board_overview_cursor_excludes_superseded_rows(self):
        room = new()["room"]
        self.call(new(room=room))
        keys = [self.board_change(room,n,type="todo",text=str(n),person=None,source=None) for n in range(35)]
        query = dict(overview=True,person=None)
        page = self.call(query,"/board")
        self.assertEqual(page["total"],35)
        self.assertEqual([r["key"] for r in page["rows"]],keys[:2:-1])
        self.board_change(room,35,type="done",key=keys[0],done=True)
        self.board_change(room,36,type="edit",key=keys[1],person=None,text="新内容")
        more = self.call(dict(query,before=page["next"]),"/board")
        self.assertEqual(more["total"],34)
        self.assertEqual([r["key"] for r in more["rows"]],[keys[2]])
        self.assertIsNone(more["next"])
        self.board_change(room,37,type="done",key=keys[0],done=False)
        fresh = self.call(query,"/board")
        self.assertEqual(fresh["total"],35)
        self.assertEqual([r["text"] for r in fresh["rows"][:2]],["0","新内容"])

    def test_board_overview_empty_validation_and_grant(self):
        query = dict(overview=True)
        self.assertEqual(self.call(query,"/board"),dict(version=1,actionAllowed=False,total=0,rows=[],next=None))
        for invalid in (dict(overview=1),dict(overview=False),dict(person=""),dict(person=False),
                        dict(person="mem_"+"A"*24),dict(room=str(uuid4())),dict(change={}),dict(owner="other"),
                        dict(before=True),dict(before=0),dict(before=2**53),dict(before=1.5)):
            self.call(dict(query,**invalid),"/board",409)
        owner = self.home/"desk"/".owner"
        missing = owner.with_name(".owner.missing")
        owner.rename(missing)
        try:
            self.assertEqual(self.call(query,"/board",503),{"error":"project state requires reconciliation"})
        finally:
            missing.rename(owner)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(query,"/board",403)

    def test_board_issue_identity_bound_to_original_receipt(self):
        first = new()
        self.call(first)
        room,token=first["room"],str(uuid4())
        def create(issue, code=200, source=None):
            return self.call(dict(room=room, revision=1, requestId=token, boardVersion=0,
                             change=dict(type="todo",text="工单",person=None,source=source,issueId=issue)),
                             "/board",code)
        for invalid in ("ticket",True,None,"o"*64,[]):
            create(invalid,409)
        create("a"*64,409,dict(turn=first["requestId"],actor="me"))
        create("a"*64)
        create("b"*64,409)
        self.call(dict(room=room,revision=1,requestId=str(uuid4()),boardVersion=1,
                       change=dict(type="done",key=token,done=True)),"/board")
        board=self.call(dict(room=room,probe=token),"/board")
        self.assertFalse(board["tasks"])
        self.assertEqual(board["receipt"]["issueId"],"a"*64)
        self.assertFalse(board["actionAllowed"])

    def test_board_is_private_replayable_and_keeps_message_links(self):
        muse,writer = bot_id("muse"),bot_id("libu-li2")
        first = new(kind="group",title="旧书会",people=[muse,writer])
        room = first["room"]
        self.call(first)
        unrelated = new()
        self.call(unrelated)
        def request(n,change,code=200,**kwargs):
            body = dict(room=room,revision=1,requestId=str(uuid4()),boardVersion=n,change=change)
            return self.call({**body,**kwargs},"/board",code)
        source = dict(turn=first["requestId"],actor="me")
        todo = dict(type="todo",text="核对场地",person=writer,source=source)
        for change in (dict(todo,person=bot_id("hubu")),dict(todo,text=" "),
                       dict(todo,source=dict(source,turn=unrelated["requestId"])),
                       dict(todo,source=dict(source,actor=writer)),dict(todo,effect="dispatch")):
            request(0,change,409)
        token = str(uuid4())
        saved = request(0,todo,requestId=token)
        self.assertFalse(saved["actionAllowed"])
        self.assertEqual(saved["tasks"][0]["source"],dict(turn=1,name="我",actor="me"))
        self.assertEqual(request(0,todo,requestId=token),saved)
        self.assertEqual(self.call(dict(room=room,probe=token),"/board")["receipt"]["key"],token)
        self.assertNotIn("receipt",self.call(dict(room=unrelated["room"],probe=token),"/board"))
        request(0,dict(todo,text="不一致"),409,requestId=token)
        edit = dict(type="edit",key=token,text="周五核对场地",person=None)
        request(0,edit,409)
        self.assertIsNone(request(1,edit)["tasks"][0]["person"])
        self.assertEqual(next(r for r in self.call()["rooms"] if r["id"]==room)["todoCount"],1)
        done = dict(type="done",key=token,done=True)
        self.assertFalse(request(2,done)["tasks"])
        request(3,done,409)
        self.assertEqual(request(3,dict(done,done=False))["tasks"][0]["text"],edit["text"])
        memo = dict(type="memory",text="带手套，不外借")
        result = request(4,memo)
        self.assertEqual(result["memory"],memo["text"])
        self.assertNotIn(memo["text"],str(self.call(suffix="/view/"+room)))
        self.assertEqual(request(0,todo,requestId=token),result)
        self.assertFalse(self.call(dict(room=unrelated["room"]),"/board")["tasks"])
        request(0,done,409,room=unrelated["room"])
        self.host.dialogue.close()
        self.open()
        self.assertEqual(self.call(dict(room=room),"/board"),result)
        self.assertFalse(self.host.workbench.list_goals())
        self.assertFalse(self.call()["usage"]["used"])
        self.call(dict(room=room,revision=1,alias="",archived=True,pinned=False,labelVersion=0),"/organize")
        request(5,dict(memo,text=""),409)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(dict(room=room),"/board",403)
        request(5,memo,403)

    def test_room_handoff_keeps_people_and_binds_future_order(self):
        people = [bot_id("muse"),bot_id("hubu"),bot_id("libu-li2")]
        data = new(people=people,title="周末",kind="swarm",planOnly=True)
        self.call(data)
        def transfer(n,actor,code=200,rev=1):
            return self.call(dict(room=data["room"],revision=rev,boardVersion=n,requestId=str(uuid4()),
                             change=dict(type="lead",person=actor)),"/board",code)
        transfer(0,people[0],409)
        transfer(0,bot_id("menxia"),409)
        self.assertEqual(transfer(0,people[1])["history"][0]["previous"],people[0])
        room = self.call()["rooms"][0]
        self.assertEqual(room["people"],people)
        self.assertEqual(room["lead"],people[1])
        start = new(people=people,title="周末",room=data["room"],kind="swarm",revision=1,
                    connection=self.host.dialogue.revision,mode="brief")
        profiles = self.host.dialogue.profiles()
        with self.host.deliberations._db(write=True) as db:
            scope = dict(dialogue_store.usage(db,"reservation-only",3),revision=start["connection"])
            prior = dict(start,mode="ask",to=people[0],lead=people[0])
            with self.assertRaisesRegex(dialogue_store.Conflict,"负责人已变更"):
                dialogue_store.append(db,prior,profiles,scope,dialogue.describe)
            self.assertEqual(dialogue_store.usage(db,None,3)["reserved"],0)
            with self.assertRaises(dialogue_store.Conflict):
                dialogue_store.append(db,start,profiles,scope,dialogue.describe)
            dialogue_store.append(db,dict(start,lead=people[1]),profiles,scope,dialogue.describe)
            jobs = dialogue_store.replies(db,start["requestId"])
            self.assertEqual([r["actor"] for r in jobs],[people[0],people[2],people[1]])
        transfer(1,people[0],409,rev=2)
        self.call(dict(requestId=start["requestId"]),"/stop")
        self.assertEqual(transfer(1,people[0],rev=2)["lead"],people[0])
        self.assertEqual(self.host.dialogue.profiles(),profiles)
        self.assertEqual(self.call()["usage"]["reserved"],0)

    def test_board_history_never_silently_overwrites_another_tab(self):
        room = self.call(new())["rooms"][0]["id"]
        def update(n):
            return dict(room=room,revision=1,boardVersion=n,requestId=str(uuid4()),
                        change=dict(type="memory",text="约定"+str(n)))
        with ThreadPoolExecutor(2) as pool:
            def attempt(_):
                return dispatch(self.host,PREFIX+"/dialogue/board",update(0))[0]
            self.assertEqual(sorted(pool.map(attempt,range(2))),[200,409])
        for n in range(1,18):
            result = self.call(update(n),"/board")
        earlier = self.call(dict(room=room,before=result["before"]),"/board")
        self.assertEqual([x["n"] for x in result["history"]+earlier["history"]],list(range(18,0,-1)))
        self.assertIsNone(earlier["before"])
        self.assertEqual(result["memory"],"约定17")

    def test_unread_accepts_only_actual_replies_in_their_room(self):
        note = self.call(new())["rooms"][0]
        self.assertEqual(note["unread"],0)
        self.assertIsNone(note["firstUnread"])
        for jobs in [[],[True], [1], [2,2], [0], list(range(1,66))]:
            self.call(dict(room=note["id"],jobs=jobs),"/seen",409)
        self.assertFalse(self.call()["usage"]["used"])
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(dict(room=note["id"],jobs=[1]),"/seen",403)
