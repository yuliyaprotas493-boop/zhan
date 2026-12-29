"""python -IB scripts/test_zhan_first_text.py /path/to/zhan-project

Boot the verified installation. All projects and account identities in this
suite are temporary. The installed text programs perform their own work and
verification. No model, independent human signature, or user acceptance.
"""
from base64 import b64encode
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import runpy
import sqlite3
import sys
from time import monotonic, sleep
import unittest
from unittest.mock import patch


ASK="把“个人资料”改成“个人数据目录”。"
BASE={"开始.md":"# 个人资料\n打开个人资料。\n", "附录.txt":"不变\r\n",
      "labels.json":'{"first":"个人资料","second":42}\n'}


@unittest.skipUnless(__name__=="__main__","requires the installed text programs")
class FirstText(unittest.TestCase):
    def setUp(self):
        self.assertTrue(seal.intact(full=True))
        self.t=t=qa.FollowUps()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.w=t.w
        self.call=t.call
        self.note=t.idea(ASK)
        self.session=self.call(qa.DESK)["projectShelf"]["session"]
        self.people=self.call(qa.SHELF+"/programs",dict(session=self.session))

    def selection(self,note=None):
        note=note or self.note
        return dict(session=self.session,topicId=note["id"],revision=note["revision"])

    def request(self,source=None):
        contents,files=[],[]
        for name,text in (source or BASE).items():
            raw=text.encode()
            files.append(dict(path=name,size=len(raw),sha256=sha256(raw).hexdigest()))
            contents.append(b64encode(raw).decode("ascii"))
        return dict(self.selection(),form=dict(title="初次交办文件",orders=1,files=files,**self.people),
                    contents=contents)

    def prepare(self,orders=1):
        body=self.request()
        body["form"]["orders"]=orders
        view=self.call(PATH+"prepare",body)
        self.assertEqual(set(view),{"creating","text","topicId","revision","project","textPlan"})
        self.assertIs(view["creating"],True)
        self.assertEqual((view["topicId"],view["revision"],view["text"]),(self.note["id"],1,ASK))
        self.assertEqual(view["textPlan"],dict(before="个人资料",after="个人数据目录",
                                             matches={"开始.md":2,"labels.json":1}))
        project=view["project"]
        for k,v in body["form"].items():
            self.assertEqual(project[k],v)
        self.assertEqual(project["remaining"],orders)
        self.empty()
        return project["id"],dict(body,preview=project["preview"])

    def empty(self):
        self.assertEqual(self.call(qa.SHELF),dict(items=[],blocked=0))
        self.assertEqual(self.call(qa.FOLLOW),dict(items=[],blocked=0))
        shelf=self.w.servers[-1].desktop_turn.shelf
        self.assertFalse(any(shelf.root.glob("*/project")))
        self.assertFalse(any(shelf.root.glob("**/samples")))

    @contextmanager
    def withhold_appendix(self):
        """Move only the auditor's zero-hit file, after staging, before commit."""
        register=intake._register
        kept=self.w.home/"offline.txt"
        moved=[]
        def register_then_interrupt(manager,db,*args,**kwargs):
            ref=register(manager,db,*args,**kwargs)
            count,=db.execute("SELECT count(*) FROM development_pending WHERE mandate=?",(ref,)).fetchone()
            self.assertEqual(count,1)
            self.assertFalse((manager.host.project.parent/"work/records"/ref).exists())
            file=manager.host.project.parent.parent/"reference/samples/附录.txt"
            self.assertEqual(file.read_bytes(),BASE["附录.txt"].encode())
            file.rename(kept)
            moved.append(file)
            return ref
        try:
            with patch.object(intake,"_register",register_then_interrupt):
                yield
        finally:
            if kept.exists():
                kept.rename(moved[0])
        self.assertEqual(len(moved),1)

    def counts(self,data,orders,*,returns=0,pending=0):
        expected={"requests":orders,"development_orders":orders,"development_returns":returns,
                  "development_reuse":0,"development_pending":pending,"development_retries":0}
        with closing(sqlite3.connect((data/"work/goals/.requests.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            for table,n in expected.items():
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone(),(n,),table)

    def contents(self,data):
        return {f.name:sha256(f.read_bytes()).hexdigest() for f in (data/"work/records").iterdir()
                if f.is_file()}

    def deliver(self,body,action="create",*,interrupt_revision=False):
        desk=self.w.switch("commissions/"+action,body,"project")
        info=desk["projectShelf"]
        self.assertTrue(info["continueWork"])
        self.assertNotIn("relayWork",info)
        gid=info["focusGoal"]
        self.assertEqual([row["id"] for row in desk["workspaces"]],[gid])
        self.t.check_goal(gid,ASK)
        data=self.w.servers[-1].stage_e.personal_intake.data
        stage=data/"work/goals"/gid
        until=monotonic()+180
        report=stage/"verification-report.json"
        while True:
            if report.is_file():
                result=json.loads(report.read_bytes())
                if result["verdict"]!="PENDING":
                    break
            if monotonic() >= until:
                steps=("order-1.json","trial-1.json","meta.json","verification-report.json",
                       "development-paused","development-stop.json")
                self.fail("the installed checks did not finish, present "
                          + ", ".join(p for p in steps if (stage/p).exists()))
            sleep(.25)
        self.assertEqual(result["verdict"],"PASS")
        for name in ("integrity_passed","task_passed","automaticDeliveryCheck"):
            self.assertIs(result[name],True)
        self.t.check_goal(gid,ASK)
        self.assertFalse((stage/"acceptance.json").exists())
        self.assertEqual({p.name for p in stage.parent.glob("g-*")},{gid})
        for name,text in BASE.items():
            self.assertEqual((data/"samples"/name).read_bytes(),text.encode())
        self.counts(data,1)
        if interrupt_revision:
            cap=json.loads((stage/"meta.json").read_bytes())["capsule"]["integrity"]
            change=dict(action="revise",reason="把“个人资料”改成“用户档案”。",capsuleSha256=cap)
            saved=self.contents(data)
            with self.withhold_appendix():
                self.call(qa.DESK+"/"+gid+"/return",change,status=409)
            self.counts(data,1)
            self.assertEqual(saved,self.contents(data))
            self.assertFalse((stage/"owner-return.json").exists())
            self.assertEqual(self.call(qa.DESK+"/"+gid)["projectDelivery"]["ownerReturn"],
                             dict(status="available",remaining=1))
        self.t.back()
        return gid

    def test_work_checks_and_original_survive_restart_without_another_order(self):
        key,body=self.prepare()
        gid=self.deliver(body)
        self.w.stop()
        self.w.start()
        self.call(PATH+"create",body,status=409)
        self.t.inspect(key,0)
        self.assertEqual(self.call(qa.IDEAS+"/"+self.note["id"]),self.note)
        row,=self.call(qa.FOLLOW)["items"]
        self.assertEqual((row["id"],row["topicId"],row["phase"]),(key,self.note["id"],"returned"))
        _,plain=self.w.inspect(key)
        reopened=self.w.switch("reopen",dict(plain,link=row["link"]),"project")
        self.assertEqual(reopened["projectShelf"]["focusGoal"],gid)
        self.assertEqual([x["id"] for x in reopened["workspaces"]],[gid])
        self.t.check_goal(gid,ASK)

    def test_reread_all_files_and_reject_foreign_grants(self):
        _,body=self.prepare()
        changed=self.request(dict(BASE,**{"附录.txt":"换件\r\n"}))
        normal={k:body[k] for k in ("form","contents","preview")}
        plain=self.call(qa.SHELF+"/preview",dict(form=normal["form"]))
        self.call(qa.SHELF+"/create",normal,status=409)
        for other in (dict(body,preview=plain["preview"]),dict(changed,preview=body["preview"]),
                      dict(body,contents=changed["contents"]),dict(body,form=dict(body["form"],orders=2)),
                      dict(body,receive=True),dict(body,text=ASK),dict(body,contents=body["contents"][:-1])):
            self.call(PATH+"create",other,status=409)
        self.call(PATH+"engineering/create",body,status=409)
        self.call(PATH+"prepare",dict(self.selection(),form=self.w.form,contents=self.w.contents),status=409)
        self.call(PATH+"prepare",dict(self.selection(),form=normal["form"]),status=409)
        self.call(PATH+"prepare",self.request(),authenticated=False,status=403)
        self.empty()

    def test_missing_phrase_unrelated_request_and_json_key(self):
        for source in ({"读我.md":"没有可改的句子"}, {"资料.json":'{"个人资料":4}'},
                       {"太多.txt":"个人资料"*4097}):
            issue=self.call(PATH+"prepare",self.request(source),status=409)
            self.assertIs(issue.get("textScope"),True)
            self.assertNotIn("太多.txt",str(issue))
        vague=self.t.idea("帮我看看这几份文件，哪里还能更好。")
        issue=self.call(PATH+"prepare",dict(self.request(),**self.selection(vague)),status=409)
        self.assertIs(issue.get("textScope"),True)
        self.empty()

    def test_paused_updated_hidden_and_revoked_note(self):
        _,body=self.prepare()
        for kind,attrs,restore in (("pause",{},("resume",{})),
                                   ("visibility",dict(hidePreview=True),("visibility",dict(hidePreview=False)))):
            stopped=self.t.change(self.note,kind,**attrs)
            # Hidden or stopped discussions are inaccessible, even to a client
            # presenting the correct version. A stale grant on an open note is 409.
            self.call(PATH+"create",body,status=403)
            self.call(PATH+"prepare",dict(self.request(),**self.selection(stopped)),status=403)
            self.note=self.t.change(stopped,restore[0],**restore[1])
            self.call(PATH+"create",dict(body,revision=self.note["revision"]),status=409)
        updated=self.t.change(self.note,"revise",text="把“个人资料”改成“故乡”。")
        self.call(PATH+"create",dict(body,revision=updated["revision"]),status=409)
        self.t.change(updated,"withdraw")
        self.call(PATH+"create",body,status=403)
        self.empty()

    def test_program_stopped_after_preview(self):
        _,body=self.prepare()
        (text_programs.location(self.w.profile)/"reviewer"/"STOP").touch()
        self.call(PATH+"create",body,status=409)
        self.empty()

    def test_interruption_before_order_requires_fresh_explicit_consent(self):
        key,body=self.prepare()
        with patch.object(personal_intake._Connection,"handoff",side_effect=OSError("interrupted")):
            desk=self.w.switch("commissions/create",body,"personal")
        self.assertTrue(desk["projectShelf"]["unavailable"])
        self.t.inspect(key,1)
        self.assertFalse(self.call(qa.FOLLOW)["items"])
        self.call(PATH+"create",body,status=409)
        source=dict(self.selection(),id=key,session=desk["projectShelf"]["session"])
        preview=self.call(PATH+"preview",source)
        self.assertNotIn("creating",preview)
        self.deliver(dict(source,preview=preview["project"]["preview"]),"open")
        self.t.inspect(key,0)

    def test_reference_loss_rolls_back_the_original_pending_order_and_in_project_request(self):
        key,body=self.prepare()
        with self.withhold_appendix():
            desk=self.w.switch("commissions/create",body,"personal")
        self.assertTrue(desk["projectShelf"]["unavailable"])
        data=self.w.servers[-1].desktop_turn.shelf.location(key)
        self.counts(data,0)
        self.assertFalse(self.call(qa.FOLLOW)["items"])
        _,opening=self.w.inspect(key)
        self.w.switch("reopen",opening,"project")
        saved=self.contents(data)
        with self.withhold_appendix():
            self.call("/goals",dict(text=ASK,requestId="direct-first"),status=409)
        self.counts(data,0)
        self.assertEqual(saved,self.contents(data))
        self.assertFalse(self.call(qa.DESK)["workspaces"])
        self.t.back()
        self.t.inspect(key,1)

    def test_reference_loss_does_not_return_a_delivery_or_charge_for_rework(self):
        key,body=self.prepare(orders=2)
        self.deliver(body,interrupt_revision=True)
        self.t.inspect(key,1)

    def test_committed_pair_survives_two_publication_interruptions_and_restart(self):
        from stage_e import owner_return
        key,body=self.prepare(orders=2)
        gid=self.deliver(body)
        self.w.switch("reopen",self.t.inspect(key,1),"project")
        connection=self.w.servers[-1].stage_e.personal_intake
        data=connection.data
        stage=data/"work/goals"/gid
        content=data/"work/records"
        path=qa.DESK+"/"+gid
        change=dict(action="revise",reason="把“个人资料”改成“用户档案”。",
                    capsuleSha256=json.loads((stage/"meta.json").read_bytes())["capsule"]["integrity"])
        # SQL committed, neither pointer nor content record published.
        with patch.object(owner_return,"_publish",side_effect=OSError("interrupted")):
            self.call(path+"/return",change,status=503)
        self.counts(data,2,returns=1,pending=1)
        with closing(intake._db(connection.manager,read_only=True)) as db:
            ref,child=db.execute("SELECT receipt,successor FROM development_returns").fetchone()
            order,=db.execute("SELECT mandate FROM development_pending").fetchone()
            pending,receipt=intake.pending(db,order)
            self.assertEqual(pending["afterReturn"]["receipt"],ref)
            self.assertEqual(receipt["successor"],child)
        self.assertFalse((content/ref).exists() or (content/order).exists())
        self.assertFalse((stage/"owner-return.json").exists())
        result=self.call(path)["projectDelivery"]["ownerReturn"]
        self.assertEqual((result["status"],result["nextGoal"]),("returned",child))
        # The same request can only republish the already committed pair.
        # Interrupt after the owner's receipt but before the successor mandate.
        host=connection.manager.host
        publish=host.store
        def interrupt(kind,item):
            if kind=="mandate" and item["goal"]==child:
                raise OSError("interrupted second file")
            return publish(kind,item)
        with patch.object(host,"store",interrupt):
            self.call(path+"/return",change,status=503)
        self.assertEqual(json.loads((content/ref).read_bytes()),[owner_return.KIND,receipt])
        self.assertFalse((content/order).exists())
        self.counts(data,2,returns=1,pending=1)
        self.w.stop()
        self.w.start()
        self.w.switch("reopen",self.t.inspect(key,0),"project")
        self.counts(data,2,returns=1)
        self.assertEqual(json.loads((content/order).read_bytes()),["mandate",pending])
        self.assertEqual(json.loads((stage.parent/child/"mandate.json").read_bytes()),order)
        self.assertEqual(self.call(path+"/return",change)["projectDelivery"]["ownerReturn"],result)
        self.assertEqual(self.call(qa.DESK+"/"+child)["development"]["returnOf"],
                         dict(goal=gid,reason=change["reason"]))
        self.assertFalse(list(stage.parent.glob("g-*/acceptance.json")))
        self.counts(data,2,returns=1)
        self.t.back()

    def interrupt_read(self,*,reappoint):
        from members.office import change_office, office
        from stage_e import project_commission

        key,body=self.prepare()
        submit=project_commission.submit
        changed=[]

        def interrupt(current,prior):
            manager=current.host.changes
            service=manager.wb.text_service
            register=intake._register
            originals=service.originals
            revoked=current.desktop.profile/"desk/DELIBERATIONS_REVOKED"
            staged=None

            def stage(m,db,*args,**kwargs):
                nonlocal staged
                ref=register(m,db,*args,**kwargs)
                self.assertIs(m,manager)
                self.assertEqual(db.execute("SELECT count(*) FROM development_pending").fetchone(),(1,))
                staged=db
                return ref

            def read():
                data=originals()
                if staged is not None and not changed:
                    self.assertTrue(staged.in_transaction)
                    if reappoint:
                        before=manager.assigned_team()["engineering"]
                        person=before["holder"]
                        for action,extra in (("release",{}),("appoint",dict(seatId="core.engineering"))):
                            change_office(manager.registry,person,dict(action=action,requestId="reading-"+action,
                                version=office(manager.registry,person)["version"],**extra),authorize=manager.check)
                        after=manager.assigned_team()["engineering"]
                        self.assertEqual(after["holder"],person)
                        self.assertNotEqual(after["term"],before["term"])
                    else:
                        revoked.touch(exist_ok=False)
                    changed.append(True)
                return data

            try:
                with patch.object(intake,"_register",stage),patch.object(service,"originals",read):
                    return submit(current,prior)
            finally:
                if changed and not reappoint:
                    revoked.unlink()

        with patch.object(project_commission,"submit",interrupt):
            desk=self.w.switch("commissions/create",body,"personal")
        self.assertEqual(changed,[True])
        self.assertTrue(desk["projectShelf"]["unavailable"])
        self.counts(self.w.servers[-1].desktop_turn.shelf.location(key),0)
        self.t.inspect(key,1)
        self.assertFalse(self.call(qa.FOLLOW)["items"])

    def test_source_revoked_during_final_read_does_not_charge(self):
        self.interrupt_read(reappoint=False)

    def test_new_term_during_final_read_does_not_charge(self):
        self.interrupt_read(reappoint=True)

    def test_large_import_limited_to_transferring_a_copy(self):
        body=self.request(dict(BASE,**{"附录.txt":"appendix\n"*120000}))
        size=len(json.dumps(body).encode())
        self.assertGreater(size,1_000_000)
        self.assertIs(self.call(PATH+"prepare",body)["creating"],True)
        with closing(HTTPConnection("127.0.0.1",self.w.port,timeout=10)) as http:
            http.request("POST",loop.PREFIX+PATH+"preview",headers={
                "Origin":f"http://127.0.0.1:{self.w.port}","Cookie":self.w.cookie,
                "Content-Type":"application/json","Content-Length":str(size)})
            with http.getresponse() as reply:
                self.assertEqual(reply.status,400)
                self.assertNotIn("launch",json.loads(reply.read()))
        self.empty()


if __name__=="__main__":
    if not sys.flags.isolated or len(sys.argv)<2:
        raise SystemExit(__doc__)
    root=Path(sys.argv.pop(1)).resolve(strict=True)
    app=runpy.run_path(str(root/"start.py"))
    seal=app["boot"]()
    from stage_e import development_intake as intake, personal_intake, text_programs
    from stage_e.planner import REPO
    assert REPO==seal.root==root
    print("installed",seal.identity(),flush=True)
    fixture=runpy.run_path(str(Path(__file__).with_name("test_zhan_commission_relay.py")))["fixture"]
    loop=fixture("test_workspace_switch")
    loop.WorkspaceSwitch.installed=(app,seal)
    qa=fixture("test_idea_authority_qa")
    PATH=qa.SHELF+"/commissions/"
    unittest.main(verbosity=2)
