"""Owner-scoped, disposable databases. No real model, external channel or credentials."""
from base64 import b64encode
from datetime import datetime, timezone
from hashlib import sha256
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import digest
from . import channel_desk, dialogue, dialogue_store as store, member_audit as audit, personal_space
from . import approval_inbox, dialogue_incidents, dialogue_inference, member_routines, offline_inference
from . import room_handoffs, source_watch
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX
from .test_dialogue_incidents import reserve

_PRIVATE = "私密内容不可外露"


def uid():
    return str(uuid4())


class Audit(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.host=personal_space.open_space(self.home,create=True)
        self.enterContext(dialogue.opened(self.host))
        self.service=self.host.dialogue
        self.service.start()
        self.a,self.b=bot_id("muse"),bot_id("hubu")
        self.room=uid()
        self.group=dict(kind="group",title=_PRIVATE,people=[self.a,self.b],room=self.room)

    def call(self, path, body, want=200):
        status,data,kind=dispatch(self.host,PREFIX+"/dialogue"+path,body)
        self.assertEqual((status,kind),(want,"json"),data.get("error"))
        return data

    def page(self, **body):
        result=self.call("/audit",body)
        self.assertIs(result["actionAllowed"],False)
        self.assertFalse(result["partial"])
        for private in (_PRIVATE, str(self.home), "Bearer ", "example.invalid", "doc:"):
            self.assertNotIn(private,str(result))
        return result

    def rows(self,**body):
        return self.page(**body)["rows"]

    def note(self):
        self.call("",dict(self.group,text=_PRIVATE+" /home/private Bearer abc",mode="note",requestId=uid(),
                          revision=0,quote=None,to=None))

    def test_empty_missing_tables_rejected_filters_and_revocation(self):
        self.assertEqual(self.rows(),[])
        self.note()
        self.assertEqual(self.rows(),[])
        for invalid in [None,["all"],dict(kind="raw"),dict(actor="/private/x"),dict(before=[1,True,2]),
                        dict(before=1),dict(approve=True),dict(start=-1),dict(start=10,end=10)]:
            self.call("/audit",invalid,409)
        with self.host.deliberations._db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='member_audit_log'").fetchone())
        with patch.object(self.host,"personal_space",False):
            self.call("/audit",{},403)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call("/audit",{},403)

    def test_connection_decisions_and_transaction_rollback(self):
        self.service.available="测试"
        self.service.ceiling=8
        self.service.fingerprint="fixture"
        allow=dict(model="测试",limit=3,threads=1,revision=self.service.revision)
        self.call("/connection",dict(allow,limit=9),409)
        self.assertEqual(self.rows(kind="authorization"),[])
        with patch.object(dialogue,"verify",return_value={"fingerprint":"fixture"}):
            self.call("/connection",allow)
        self.call("/connection",allow,409)
        self.call("/connection",dict(allow,limit=0,revision=self.service.revision))
        with self.assertRaises(ValueError):
            with self.host.deliberations._db(write=True) as db:
                audit.record_connection(db,5,2,0,0)
                raise ValueError("rollback")
        events=self.rows(kind="authorization")
        self.assertEqual([r["title"] for r in events],["停止本机模型回复授权","授权本机模型回复"])
        self.assertIn("3 次",events[-1]["detail"])
        self.assertEqual(self.rows(actor=self.a),[])
        self.assertIsNone(self.service.thread)

    def test_preference_versions_restore_and_scoped_documents(self):
        self.note()
        for field,route,scope in [("note","/preferences",dict(actor=self.a)),
                                  ("instruction","/preferences",dict(actor=self.b)),
                                  ("MEMORY.md","/documents",dict(actor=self.a,room=self.room,document="MEMORY.md")),
                                  ("SOUL.md","/documents",dict(actor=self.b,room=self.room,document="SOUL.md"))]:
            view=self.call(route,scope)
            for change in [dict(field=field,text=_PRIVATE),dict(field=field,text=""),dict(restore=1)]:
                body=dict(scope,version=view["stamp"],requestId=uid(),change=change)
                view=self.call(route,body)
                self.call(route,body)
        self.assertEqual(len(self.rows(kind="memory")),12)
        for member in (self.a,self.b):
            rows=self.rows(actor=member)
            self.assertEqual(len(rows),6)
            self.assertEqual(sum(r["room"]==self.room for r in rows),3)
            self.assertEqual(sum("取自版本 1" in r["detail"] for r in rows),2)
            self.assertTrue(all(r["actor"]==member and r["source"]=="journal" for r in rows))

    def test_depth_audit_records_only_member_and_versions(self):
        view = self.call("/preferences",dict(actor=self.a))
        for change in (dict(field="answerDepth",text="brief"),dict(field="answerDepth",text="detailed"),dict(restore=1)):
            view = self.call("/preferences",dict(actor=self.a,version=view["stamp"],requestId=uid(),change=change))
        rows = self.rows(kind="memory",actor=self.a)
        self.assertEqual([r["title"] for r in rows],["恢复回答深度","更新回答深度","首次保存回答深度"])
        self.assertIn("取自版本 1",rows[0]["detail"])
        self.assertNotIn("brief",str(rows))
        self.assertNotIn("detailed",str(rows))
        self.assertEqual(self.rows(kind="memory",actor=self.b),[])

    def test_room_changes_context_and_tasks(self):
        self.note()
        for n,change in enumerate([dict(type="memory",text=_PRIVATE),
            dict(type="todo",text=_PRIVATE,person=self.a,source=None),dict(type="lead",person=self.b)]):
            self.call("/board",dict(room=self.room,revision=1,boardVersion=n,requestId=uid(),change=change))
        self.call("/context",dict(op="policy",room=self.room,revision=1,session=self.service.revision,
                                 n=0,job=0,auto=True,threshold=61))
        self.assertIn("61%",self.rows(kind="context")[0]["detail"])
        self.assertEqual(len(self.rows(actor=self.a)),2)
        self.assertEqual(self.rows(actor=self.b)[0]["others"],[self.a])
        self.assertEqual(self.rows(kind="memory")[0]["title"],"更新话题约定")

    def test_real_experience_chain_and_legacy_scope(self):
        book=self.host.deliberations
        topic=book.record("",dict(requestId=uid(),text=_PRIVATE,hidePreview=True))["id"]
        changes=[dict(kind="option",option=_PRIVATE),dict(kind="choose",option=_PRIVATE),
                 dict(kind="outcome",text=_PRIVATE,impact="confirmed"),
                 dict(kind="remember",outcomeRevision=4,trigger=_PRIVATE),
                 dict(kind="forget",outcomeRevision=4)]
        for n,change in enumerate(changes,1):
            book.record(topic,dict(change,expectedRevision=n,requestId=uid()))
        rows=self.rows(kind="memory")
        self.assertEqual(len(rows),4)
        self.assertTrue(all(r["topic"]==topic for r in rows))
        self.assertEqual(self.rows(actor=self.a),[])
        root=Path(self.enterContext(TemporaryDirectory()))
        self.host.workbench.legacy_source=root
        scope=channel_desk._scope(root,book)
        with book._db(write=True) as db:
            for kind,choice in [("approval","approve"),("failed","resume")]:
                issue=dict(id=uid(),kind=kind,title=_PRIVATE,actions=[choice])
                channel_desk._record(db,scope,[issue],dict(id=issue["id"],choice=choice,note=_PRIVATE))
        self.assertEqual(len(self.rows(kind="channel")),2)
        self.host.workbench.legacy_source=Path(self.enterContext(TemporaryDirectory()))
        self.assertEqual(self.rows(kind="channel"),[])
        self.host.workbench.legacy_source=None
        self.assertFalse(self.page(kind="channel")["legacy"])

    def test_rolling_snapshot_is_not_an_append_log(self):
        read=lambda: self.call("/routines",dict(actor=self.a))["items"]["todos"]["stamp"]
        save=dict(actor=self.a,kind="todos",action="save",schedule=dict(type="interval",hours=2),
                  stamp=read(),requestId=uid())
        self.call("/routines",save)
        self.call("/routines",save)
        self.call("/routines",dict(actor=self.a,kind="todos",action="run",stamp=read(),requestId=uid()))
        rows=self.rows(kind="routine")
        self.assertEqual([r["source"] for r in rows],["snapshot","journal"])
        self.assertEqual(rows[0]["by"],"owner")
        with self.host.deliberations._db(write=True) as db:
            member_routines._run(db,self.a,"todos",store.now(),due=rows[0]["at"],skipped=3)
        run=self.rows(kind="routine",actor=self.a)[0]
        self.assertEqual(run["by"],"system")
        self.assertIn("跳过 3 个",run["detail"])
        self.assertEqual(self.rows(actor=self.b),[])

    def test_approval_timestamps_are_bound_to_the_current_personal_inbox(self):
        root=self.host.root/"approval-inbox"
        approval_inbox.prepare(root)
        stamp=store.now()
        clock=self.enterContext(patch.object(approval_inbox,"now",return_value=stamp))
        rid="d"*32
        card=dict(id=rid,agent="codex",kind="permission",sessionId=_PRIVATE,toolName=_PRIVATE,
                  summary=_PRIVATE,answerable=True,evidence="live hook PermissionRequest",
                  createdAtMs=stamp-20,expiresAtMs=stamp+1000)
        pending=root/"pending"/(rid+".json")
        pending.write_text(store.encode(card))
        with patch.object(approval_inbox,"_scan") as scan:
            self.assertFalse(self.page(kind="approval")["inbox"])
            self.host.workbench.approval_inbox=root
            self.assertEqual(self.rows(actor=self.a),[])
            self.assertEqual(self.rows(kind="routine"),[])
            scan.assert_not_called()
        first,=self.rows(kind="approval")
        self.assertEqual(first["at"],stamp-20)
        item,=self.call("/approvals",None)["rows"]
        self.call("/approvals",dict(id=item["id"],choice="deny"))
        decision=loads((root/"decisions"/pending.name).read_text())
        sent,original=self.rows(kind="approval")
        self.assertEqual(original,first)
        self.assertEqual((sent["at"],sent["by"]),(stamp,"owner"))
        self.assertEqual(self.rows(kind="approval",end=stamp),[first])
        clock.return_value=stamp+30
        done=root/"done"/pending.name
        done.write_text(store.encode(dict(card,decision=decision,settledAtMs=stamp+10)))
        pending.unlink()
        events=self.rows()
        self.assertEqual(events[1:],[sent,first])
        self.assertEqual(events[0]["at"],stamp+10)
        self.assertEqual([r["cursor"][1] for r in events],[16,15,14])
        self.assertEqual(len({r["cursor"][2] for r in events}),1)
        self.assertTrue(all(r["source"]=="inbox" and not r["actor"] for r in events))
        for value in (rid,item["id"],decision["source"],"toolName","sessionId"):
            self.assertNotIn(value,str(events))
        self.service.close()
        self.host=personal_space.open_space(self.home)
        self.enterContext(dialogue.opened(self.host))
        self.service=self.host.dialogue
        self.service.start()
        self.assertEqual(self.rows(),[])
        self.host.workbench.approval_inbox=root
        self.assertEqual(self.rows(),events)
        done.write_text(store.encode(dict(card,decision=decision,settledAtMs=stamp-10)))
        damaged=self.call("/audit",dict(kind="approval"))
        self.assertTrue(damaged["partial"])
        self.assertEqual(damaged["rows"],[])
        self.host.workbench.approval_inbox=self.home
        self.call("/audit",dict(kind="approval"),403)

    def test_inspection_projects_only_existing_changes_from_the_mounted_watch(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.host.workbench.legacy_source=root
        at=1_810_000_000_000
        self.enterContext(patch.object(source_watch,"now",return_value=at))
        path=root/"cost-live.json"
        doc=dict(generatedAt=datetime.fromtimestamp(at/1000,timezone.utc).isoformat(),ledgerRows=1)
        path.write_text(store.encode(doc))
        self.assertEqual(self.rows(kind="inspection"),[])
        self.assertFalse(hasattr(self.service,"source_watch"))
        self.call("/sources",None)
        path.write_text(_PRIVATE)
        self.call("/sources",None)
        failed,=self.rows(kind="inspection")
        self.assertEqual(failed["detail"],"从「正常」变为「无法读取」。")
        path.write_text(store.encode(doc))
        with patch.object(source_watch,"_read") as read:
            self.assertEqual(self.rows(),[failed])
            read.assert_not_called()
        self.call("/sources",None)
        recovered,original=self.rows(kind="inspection")
        self.assertEqual(original,failed)
        self.assertEqual(recovered["detail"],"从「无法读取」变为「正常」。")
        self.assertEqual((recovered["source"],recovered["by"]),("session","system"))
        self.assertEqual(self.rows(kind="inspection",actor=self.a),[])
        self.assertEqual(self.rows(before=recovered["cursor"]),[failed])
        self.assertNotIn("cost-live.json",str(failed))
        # Force the original session's deque to roll over at one timestamp.
        watch=self.service.source_watch
        with watch.lock:
            for i in range(80):
                watch._transition("cost","费用","current" if i%2 else "invalid",at,_PRIVATE)
        first=self.page(kind="inspection")
        with watch.lock:
            watch._transition("cost","费用","invalid",at,_PRIVATE)
        second=self.page(kind="inspection",before=first["next"])
        self.assertEqual([r["cursor"][2] for r in first["rows"]+second["rows"]],list(range(82,34,-1)))
        self.host.workbench.legacy_source=None
        self.assertEqual(self.rows(kind="inspection"),[])

    def test_context_links_original_participants_and_work_requires_a_real_reply(self):
        req=reserve(self.service,mode="each",title=_PRIVATE)
        room=req["room"]
        def answer():
            result=dict(text=_PRIVATE,prompt=85,completion=7,contextMeter=dict(window=100))
            with self.service.check()._db(write=True) as db:
                db.execute("UPDATE dialogue_work SET status='answered',finished=?,result=? WHERE status='queued'",
                           (store.now(),store.encode(result)))
        def change(op,**options):
            detail=self.call("/context",dict(room=room,op="detail"))
            row=detail["row"]
            self.call("/context",dict(op=op,room=room,session=detail["session"],revision=row["revision"],
                                      job=row["reading"]["job"],n=row["state"]["n"],**options))
        self.assertEqual(len(self.rows(kind="work",actor=self.a)),1)
        answer()
        self.assertEqual(len(self.rows(kind="work",actor=self.a)),2)
        change("approve")
        with self.service.check()._db(write=True) as db:
            follow=dict(req,revision=1,requestId=uid(),mode="ask",to=self.a)
            store.append(db,follow,self.service.profiles(),dict(model="fixture",remaining=1,
                         revision=self.service.revision),dialogue.describe)
        answer()
        change("withdraw")
        change("reject")
        change("policy",auto=False,threshold=90)
        both=self.rows(kind="context",actor=self.b)
        self.assertEqual([r["title"] for r in both],["撤回上下文摘录","批准压缩上下文"])
        self.assertTrue(all(r["turn"]==1 and r["others"]==[self.a] and r["actor"]==self.b for r in both))
        self.assertEqual(self.rows(kind="context",actor=self.a)[1:],both)
        self.assertEqual(self.rows(kind="context")[0]["actor"],None)
        with self.service.check()._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=NULL WHERE turn=?",(follow["requestId"],))
        rejected=self.call("/audit",dict(kind="work",actor=self.a))
        self.assertTrue(rejected["partial"])
        self.assertEqual(sum(r["source"]=="result" for r in rejected["rows"]),1)

    def test_52_simultaneous_events_and_exclusive_day_end(self):
        with self.host.deliberations._db(write=True) as db:
            for n in range(52):
                audit.record_routine(db,self.a,"review","save",n+1,500)
            audit.record_routine(db,self.b,"lead","pause",1,501)
        before=None
        rows=[]
        while True:
            page=self.page(actor=self.a,start=500,end=501,**({"before":before} if before else {}))
            rows.extend(page["rows"])
            before=page["next"]
            if before is None:
                break
        self.assertEqual(len(rows),52)
        self.assertEqual(len({tuple(r["cursor"]) for r in rows}),52)
        self.assertEqual(rows,sorted(rows,key=lambda r:r["cursor"],reverse=True))
        self.assertEqual(len(self.rows(start=501,end=502)),1)

    def test_mixed_pages_are_stable_across_a_newer_request_and_expired_old_ones(self):
        root=self.host.root/"approval-inbox"
        approval_inbox.prepare(root)
        self.host.workbench.approval_inbox=root
        stamp=store.now()
        self.enterContext(patch.object(approval_inbox,"now",return_value=stamp+20))
        def request(i,at):
            rid=f"{i:032x}"
            card=dict(id=rid,agent="codex",kind="permission",sessionId=_PRIVATE,toolName=_PRIVATE,
                      answerable=True,evidence="live hook PermissionRequest",createdAtMs=at,expiresAtMs=at+10)
            (root/"pending"/(rid+".json")).write_text(store.encode(card))
        for i in range(51):
            request(i,stamp)
        with self.service.check()._db(write=True) as db:
            audit.record_routine(db,self.a,"review","save",1,stamp)
        expired=self.call("/approvals",None)["rows"][0]
        self.call("/approvals",dict(id=expired["id"],choice="deny"),409)
        first=self.page()
        request(51,stamp+20)
        second=self.page(before=first["next"])
        third=self.page(before=second["next"])
        ordered=first["rows"]+second["rows"]+third["rows"]
        self.assertIsNone(third["next"])
        self.assertEqual(len(ordered),len({tuple(r["cursor"]) for r in ordered}))
        self.assertEqual([r["cursor"][1] for r in ordered],[14]*51+[7])
        self.assertEqual(self.page(end=stamp+1),first)
        self.assertEqual(self.rows(actor=self.a),ordered[-1:])
        self.assertEqual(self.rows()[0]["at"],stamp+20)

    def interrupted(self):
        request=reserve(self.service,title=_PRIVATE)
        self.assertTrue(self.service._take())
        self.service.handle("stop",dict(requestId=request["requestId"]))
        return self.call("/incidents",dict(op="list",room=request["room"]))

    def settle(self,page,row,decision):
        return self.call("/incidents",dict(op="settle",room=row["room"],job=row["job"],
                         session=page["session"],proof=row["proof"],decision=decision))["row"]

    def test_incident_history_is_owner_scoped_and_survives_restart(self):
        pending=self.interrupted()
        self.assertEqual(self.rows(kind="incident"),[])
        work=self.rows(kind="work")
        self.assertEqual(len(work),4)
        cancelled,unknown=pending["rows"]
        self.assertEqual([cancelled["state"],unknown["state"]],["cancelled","unknown"])
        first=self.settle(pending,cancelled,"stopped")
        self.assertEqual(self.rows(kind="incident",actor=self.b),[])
        second=self.settle(pending,unknown,"checked")
        events=self.rows(kind="incident")
        self.assertEqual([r["title"] for r in events],["处置中断回复","处置已取消的回复"])
        self.assertEqual([r["detail"] for r in events],["本人已查明。","已知停止。"])
        history=self.call("/incidents",dict(op="list",history=True))["rows"]
        self.assertEqual(history,[second,first])
        for event,original in zip(events,history):
            self.assertEqual(self.rows(kind="incident",actor=original["actor"]),[event])
            self.assertEqual(event["cursor"],[original["at"],13,original["n"]])
            self.assertEqual((event["actor"],event["room"],event["turn"]),
                             (original["actor"],original["room"],original["turn"]))
            self.assertEqual((event["by"],event["source"]),("owner","journal"))
        self.assertNotIn("此处不是可展示的历史对话",str(events))
        self.assertNotIn(cancelled["proof"],str(events))
        self.assertEqual(self.rows(kind="work"),work)
        self.service.close()
        self.host=personal_space.open_space(self.home)
        self.enterContext(dialogue.opened(self.host))
        self.service=self.host.dialogue
        self.service.start()
        self.assertEqual(self.rows(kind="incident"),events)
        with self.service.check()._db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='member_audit_log'").fetchone())
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call("/audit",dict(kind="incident"),403)

    def test_incident_time_and_order_follow_decisions_even_for_equal_timestamps(self):
        pending=self.interrupted()
        stamp=max(r["finished"] for r in pending["rows"])
        with patch.object(dialogue_incidents,"now",return_value=stamp):
            for row in pending["rows"]:
                self.settle(pending,row,"no_retry")
        self.assertEqual(self.rows(kind="incident",end=stamp),[])
        rows=self.rows(start=stamp,end=stamp+1)
        self.assertEqual([r["actor"] for r in rows[:2]],[self.b,self.a])
        self.assertEqual([r["detail"] for r in rows[:2]],["无需重试。"]*2)
        self.assertEqual([r["kind"] for r in rows[:3]],["incident","incident","work"])
        with patch.object(audit,"_LIMIT",1):
            first=self.page()
            second=self.page(before=first["next"])
        self.assertEqual(first["rows"]+second["rows"],rows[:2])

    def test_invalid_and_invisible_incidents_are_not_projected(self):
        pending=self.interrupted()
        cancelled,unknown=pending["rows"]
        self.settle(pending,cancelled,"stopped")
        self.settle(pending,unknown,"checked")
        valid=self.rows(kind="incident",actor=self.a)
        with self.service.check()._db(write=True) as db:
            db.execute("UPDATE dialogue_incident_log SET decision='stopped' WHERE job=?",(unknown["job"],))
        page=self.call("/audit",dict(kind="incident"))
        self.assertTrue(page["partial"])
        self.assertEqual(page["rows"],valid)
        self.assertEqual(self.rows(kind="incident",actor=self.a),valid)
        with self.service.check()._db(write=True) as db:
            db.execute("UPDATE dialogue_rooms SET id=? WHERE id=?",(uid(),unknown["room"]))
        self.assertEqual(self.call("/incidents",dict(op="list",history=True))["rows"],[])
        self.assertEqual(self.rows(kind="incident"),[])

    def test_real_reservations_and_only_verified_handoffs(self):
        # Controlled test reply rows through the real prompt builder, no inference.
        key,connection=uid(),uid()
        body=dict(self.group,requestId=key,revision=0,connection=connection,mode="relay",text=_PRIVATE,to=None,quote=None)
        profiles=self.service.profiles()
        with self.host.deliberations._db(write=True) as db:
            store.append(db,body,profiles,dict(model="测试",remaining=2,revision=connection),dialogue.describe)
            for actor in (self.a,self.b):
                person=profiles[actor]
                args=dialogue._context(db,self.room,key,1,person,personal=True)
                meter={}
                req=dialogue_inference._request(offline_inference.FINGERPRINT,person,meter=meter,**args)
                result=dict(text=_PRIVATE,prompt=20,completion=10,contextMeter=meter,request=digest(req))
                stamp=room_handoffs.receipt(req,args["history"],person)
                if stamp:
                    result.update(handoff=stamp)
                db.execute("UPDATE dialogue_work SET status='answered',result=?,finished=? WHERE actor=?",
                           (store.encode(result),store.now(),actor))
        self.assertEqual(len(self.rows(kind="work")),4)
        self.assertEqual(len(self.rows(actor=self.a)),3)
        self.assertEqual(self.rows(kind="handoff")[0]["others"],[self.a])
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET result=json_set(result,'$.request','invalid') WHERE actor=?",(self.b,))
        bad=self.call("/audit",dict(kind="handoff"))
        self.assertTrue(bad["partial"])
        self.assertEqual(bad["rows"],[])

    def test_file_receipt_no_names_or_content(self):
        content=_PRIVATE.encode()
        file=dict(name="example.invalid.txt",size=len(content),bytes=b64encode(content).decode(),
                  sha256=sha256(content).hexdigest())
        key=uid()
        self.call("/transfers",dict(self.group,op="send",file=file,requestId=key,
                                    session=self.service.revision,to=[self.a],revision=0))
        fetch=dict(room=self.room,op="fetch",actor=self.a,id=key,sha256=file["sha256"])
        proof=self.call("/transfers",fetch)["proof"]
        self.call("/transfers",dict(fetch,op="confirm",proof=proof))
        rows=self.rows(kind="handoff")
        self.assertEqual(len(rows),2)
        for private in [file["sha256"],file["bytes"],proof,key]:
            self.assertNotIn(private,str(rows))
