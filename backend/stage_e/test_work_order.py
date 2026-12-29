"""Offline contract checks in throw-away workspaces. Test keys never approve a real release."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import json

from batch2_protocol import Refusal, digest
from verification import project_review as audits
from . import engineering as roles
from . import work_order
from .development import Development, validate_config
from .local_project import open_project, _publish
from .office import bind_office, bind_discussions
from .project_routes import dispatch
from .work_site import Site


class Issued(TestCase):
    def test_new_orders_can_only_pin_bounded_distinct_grant_revisions(self):
        from .work_order import file_comparisons
        self.assertEqual(file_comparisons({}), [])
        valid = ["a"*64,"c"*64]
        self.assertEqual(file_comparisons(dict(fileComparisons=valid)),valid)
        for refs in (None,False,"a"*64,{},[],[1],["c"*64,"c"*64],["z"*64],
                     ["A"*64],["a"*63],["a"*64+"\n"],[str(i)*64 for i in range(9)]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                file_comparisons(dict(fileComparisons=refs))
        with self.assertRaises(ValueError):
            file_comparisons(dict(comparisons=valid))

    def setUp(self):
        self.initialize({})

    def initialize(self,families):
        self.base=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source=self.base/"src"
        self.source.mkdir()
        (self.source/"list.tsx").write_text("export function List() {return 'all'}\n")
        (self.source/"view.css").write_text("button {display:block}\n")
        self.data=self.base/"data"
        self.work=self.data/"work"
        self.public={}
        for role in ("engineer","reviewer"):
            self.public[role]=roles.create(self.base/role,role,"test-"+role,families.get(role,role+"-fixture"))
        self.engineer=roles.Operator(self.base/"engineer","engineer")
        self.reviewer=roles.Operator(self.base/"reviewer","reviewer")
        self.conf=roles.settings(self.data,self.source,self.base/"engineer/public.json",
                                 self.base/"reviewer/public.json",1)
        self.body=dict(text="给名单增加实时姓名筛选，清空后恢复全部。",requestId="test:entry:0001")
        self.notes=dict(understanding="按姓名查找成员",rationale="复用当前名单",acceptance=["按姓名输入和清空。"])
        self.revision=self.base/"revision"
        self.host=None
        self.addCleanup(self.close)
        self.open()
        self.enterContext(mock.patch("stage_e.proposal_call.generate",side_effect=AssertionError("unexpected inference")))

    def close(self):
        if self.host:
            self.host.close()
            self.host=None

    def open(self):
        new=not (self.work/"order.json").exists()
        cfg=work_order.configuration(self.public["engineer"],self.public["reviewer"],1)
        h=self.host=open_project(self.work,self.data/"samples",work_order.OBJECTIVE,
                        organization=self.data/"organization",development=cfg)
        h.trusted_reviewer=self.public["reviewer"]
        h.rehearsal=False
        h.approved_objective=None
        auth=dict(reviewer=h.trusted_reviewer,manageSeats=h.scope,deliberations=h.scope,rehearsal=False,
                  development=dict(scope=h.scope,policy=cfg))
        _publish(self.work/"authority.json",auth)
        bind_office(h,auth)
        bind_discussions(h,auth,create=new)
        self.manager=Development(h,auth,None,create=new)
        self.queue=self.manager.queue
        self.queue.publish=lambda event: None

    def send(self,**kwargs):
        return dispatch(self.host,"/api/stage-e/goals",dict(self.body,**kwargs))

    def issue(self):
        code,view,_=self.send()
        self.assertEqual(code,200,view)
        self.goal=view["id"]
        self.folder=self.work/"goals"/self.goal
        self.queue._step(self.goal)
        order=roles.checkout(self.data,self.goal,self.engineer,self.revision)
        self.assertEqual(order["original"],self.body["text"])
        self.assertEqual(order["round"],1)
        self.ticket=digest(order)
        self.path=self.work/"private/engineering-requests"/(self.ticket+".candidate")
        return order

    def hand_back(self):
        (self.revision/"list.tsx").write_text("export function List() {return 'filter'}\n")
        return roles.submit(self.data,self.goal,self.engineer,self.ticket,self.revision,self.notes)

    def test_checkout_rechecks_permissions_before_publishing_one_copy(self):
        self.issue()
        target=self.base/"another"
        with mock.patch.object(roles,"command",wraps=roles.command) as admission:
            order,hints=roles.checkout_with_guidance(self.data,self.goal,self.engineer,target)
        self.assertEqual(digest(order),self.ticket)
        self.assertEqual(hints,[])
        self.assertTrue((target/"list.tsx").is_file())
        admission.assert_called_once()
        stopped=self.base/"stopped"
        def revoke(site):
            (self.engineer.home/"STOP").touch()
            return [["list.tsx","view.css"]]
        with mock.patch.object(roles,"_groups",side_effect=revoke),self.assertRaises(ValueError):
            roles.checkout_with_guidance(self.data,self.goal,self.engineer,stopped)
        self.assertFalse(stopped.exists())

    def test_idle_and_restart_before_and_after_submission(self):
        order=self.issue()
        self.assertEqual(self.send()[1]["id"],self.goal)
        self.assertEqual(self.send(requestId="same-text")[1]["id"],self.goal)
        code,error,_=self.send(requestId="new-goal",text="改另一个问题")
        self.assertEqual((code,error.get("orderLimitReached")),(409,True))
        self.assertFalse((self.folder/"meta.json").exists())
        self.close()
        self.open()
        self.assertEqual(Site(self.data,self.goal).ticket(1),order)
        self.queue._step(self.goal)
        self.hand_back()
        self.queue.scan()
        # The poller hands new records to the single queue worker.
        self.queue._step(self.goal)
        t,raw=Site(self.data,self.goal).trial(1)
        self.assertEqual(list(t["outputs"]),["candidate/list.tsx"])
        self.assertEqual(t["original"],self.body["text"])
        self.assertEqual(t["submission"]["engineer"],self.engineer.person)
        self.assertEqual(t["author"],self.manager.mandate(self.goal)["team"]["engineering"]["holder"])
        self.close()
        self.open()
        self.queue._step(self.goal)
        self.assertEqual(Site(self.data,self.goal).trial(1)[1],raw)
        view=self.host.view(self.goal)["development"]
        self.assertEqual((view["phase"],view["calls"],view["commissioned"]),("trial",[],True))
        self.assertFalse((self.folder/"approved-plan.json").exists())
        self.assertFalse((self.folder/"meta.json").exists())
        self.assertFalse(list(self.folder.glob("proposal-*-*")))
        self.assertEqual(len(list(self.work.glob("goals/g-*"))),1)
        self.assertEqual((self.data/"samples/list.tsx").read_bytes(),(self.source/"list.tsx").read_bytes())

    def test_invalid_signature_cannot_reach_trial(self):
        self.issue()
        self.hand_back()
        item=json.loads(self.path.read_bytes())
        item["result"]["rationale"]="改过的解释"
        self.path.write_bytes(work_order.encoded(item))
        with self.assertRaises(ValueError):
            self.queue._step(self.goal)
        self.assertFalse((self.folder/"trial-1.json").exists())
        self.assertFalse((self.folder/"meta.json").exists())

    def test_separation_and_limits(self):
        a,b=self.engineer.person,self.reviewer.person
        for key in a:
            with self.subTest(key=key),self.assertRaises(ValueError):
                work_order.configuration(a,dict(b,**{key:a[key]}),1)
        for n in (0,True,65):
            with self.assertRaises(ValueError):
                work_order.configuration(a,b,n)
        for field,override in (("calls",1),("steps",6),("version",1),("orders",True),("engine","")):
            with self.assertRaises(ValueError):
                validate_config(dict(self.manager.config,**{field:override}))
        with self.assertRaises(ValueError):
            roles.Operator(self.engineer.home,"reviewer")
        for f,g in (("GPT","openai-gpt-6"),("gpt-6.3-astra","Codex"),
                    ("qwen2.5","qwen3-4b"),("gpt","Qwen9"),("gpt","rust.v1")):
            with self.subTest(author=f,reviewer=g),self.assertRaises(ValueError):
                work_order.configuration(dict(a,family=f),dict(b,family=g),1)

    def judge_setup(self):
        self.close()
        self.initialize({"engineer":"gpt","reviewer":work_order.LOCAL_REVIEW})
        ref=self.pending()
        checks=self.base/"notes.txt"
        checks.write_text("判据\n测试夹具静态检查。\n实测\n真实读取本轮返回常量。")
        args=(*self.audit,ref,self.tested,["读取测试夹具"],[self.log],checks)
        return args

    def test_model_review_cannot_be_entered_or_unsigned(self):
        args=self.judge_setup()
        from verification import engineering_judgement as ej
        with self.assertRaises(ValueError):
            audits.decide(*args[:5],"pass","手填",*args[5:7])
        with mock.patch.object(ej.local,"generate",side_effect=AssertionError("unexpected review")):
            plan=audits.adjudicate(*args)
            self.assertEqual(plan["calls"],1)
            with self.assertRaises(ValueError):
                audits.adjudicate(*args,engine=self.base/"engine",limit=0)
        self.assertFalse((self.folder/"meta.json").exists())

    def test_fixture_opinion_binding_and_replay(self):
        # Never call a real model in a unit test or export any fixture. Test-only receipts.
        from verification import engineering_judgement as ej
        from verification.test_engineering_judgement import receipt
        args=self.judge_setup()
        engine=self.base/"engine"
        engine.mkdir()
        with mock.patch.object(ej.assets,"verify",return_value={"fingerprint":ej.assets.FINGERPRINT}), \
             mock.patch.object(ej.local,"generate",side_effect=receipt) as stub:
            row=audits.adjudicate(*args,engine=engine,limit=1)
            self.assertEqual(row["decision"],"pass")
            self.assertEqual(audits.adjudicate(*args,engine=engine,limit=0),row)
            self.assertEqual(stub.call_count,1)
        proof=self.work/"private/trial-requests"/(args[3]+".evidence")
        raw=proof.read_bytes()
        data=json.loads(raw)
        data["modelReview"]["report"]["reviews"][0]["basis"]="篡改过的文字"
        from .change_proof import check_trial_evidence
        from verification.review_sources import checksum,encode
        record=json.loads(proof.with_suffix(".decision").read_bytes())["record"]
        with self.assertRaises(ValueError):
            check_trial_evidence(proof.with_suffix(".json").read_bytes(),
                                 dict(record,evidence=checksum(encode(data))),encode(data),self.reviewer.person)
        self.queue._step(self.goal)
        self.assertTrue((self.folder/"meta.json").exists())
        change=self.host.view(self.goal)["development"]
        self.assertEqual(change["calls"],[])
        self.assertEqual(change["reviewEngine"],work_order.LOCAL_REVIEW)
        self.assertEqual(change["reviewUsage"],[dict(attempt=1,calls=1,engine=work_order.LOCAL_REVIEW,
                        elapsedMs=90,prompt=420,completion=80,total=500)])
        self.assertNotIn("rawLogs",str(change))
        self.assertFalse((self.folder/"acceptance.json").exists())

    def test_handoff_respects_revocation_and_role(self):
        self.issue()
        with self.assertRaises(ValueError):
            roles.checkout(self.data,self.goal,self.reviewer,self.base/"forbidden")
        self.assertFalse((self.base/"forbidden").exists())
        for marker in (self.folder/"development-paused",self.work/"DEVELOPMENT_REVOKED",
                       self.work/"GOVERNANCE_REVOKED",self.work/"REVOKED",self.engineer.home/"STOP"):
            marker.touch()
            with self.subTest(marker=marker.name),self.assertRaises((ValueError,Refusal)):
                self.hand_back()
            self.assertFalse(self.path.exists())
            marker.unlink()
        self.hand_back()
        (self.work/"DEVELOPMENT_REVOKED").touch()
        with self.assertRaises(Refusal):
            self.queue._step(self.goal)
        self.assertFalse((self.folder/"proposal-1.json").exists())

    def test_no_project_switch_or_vacated_source(self):
        conf=roles.settings(self.data,None,None,None,None)
        self.assertEqual(self.conf,conf)
        with self.assertRaises(ValueError):
            roles.settings(self.data,None,None,None,2)
        self.issue()
        (self.data/"samples/view.css").write_text("new content\n")
        with self.assertRaises((ValueError,Refusal)):
            self.hand_back()
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            roles.settings(self.data,None,None,None,None)

    def pending(self):
        self.issue()
        self.hand_back()
        self.queue._step(self.goal)
        self.tested=self.base/"inspected"
        self.audit=(self.data,self.goal,self.reviewer)
        self.log=self.base/"observation.txt"
        ref,trial=audits.inspect(*self.audit,self.source,self.tested)
        self.assertEqual(trial["original"],self.body["text"])
        self.assertEqual((self.tested/"list.tsx").read_bytes(),(self.revision/"list.tsx").read_bytes())
        self.log.write_text((self.tested/"list.tsx").read_text())
        return ref

    def test_review_requires_intact_sources_version_and_evidence(self):
        ref=self.pending()
        params=(*self.audit,ref,self.tested,"revise","没有实现筛选功能",["read list.tsx"])
        for logs in ([],[self.tested/"list.tsx"],[self.log,self.log],[self.data/"engineer.json"]):
            with self.assertRaises(ValueError):
                audits.decide(*params,logs)
        with self.assertRaises(ValueError):
            audits.decide(*self.audit,"0"*64,*params[4:],[self.log])
        with self.assertRaises(ValueError):
            audits.inspect(self.data,self.goal,self.engineer,self.source,self.base/"unauthorized")
        self.assertFalse((self.base/"unauthorized").exists())
        marker=self.reviewer.home/"STOP"
        marker.touch()
        with self.assertRaises(ValueError):
            audits.decide(*params,[self.log])
        marker.unlink()
        # This file is unchanged by the author and must remain part of the test copy.
        (self.tested/"view.css").write_text("wrong baseline")
        with self.assertRaises(ValueError):
            audits.decide(*params,[self.log])
        self.assertFalse((self.work/"private/trial-requests"/(ref+".decision")).exists())
        self.assertFalse((self.folder/"meta.json").exists())

    def test_only_new_changes_after_revision_and_second_return_is_terminal(self):
        ref=self.pending()
        def send_back(ref):
            return audits.decide(*self.audit,ref,self.tested,"revise","没有实现筛选功能",
                                 ["静态检查 list.tsx 的返回值"],[self.log])
        verdict=send_back(ref)
        self.assertEqual(verdict,send_back(ref))
        with self.assertRaises(ValueError):
            audits.decide(*self.audit,ref,self.tested,"pass","改口",["静态检查"],[self.log])
        self.close()
        self.open()
        self.queue._step(self.goal)
        nxt=self.base/"second"
        order=roles.checkout(self.data,self.goal,self.engineer,nxt)
        self.assertEqual((order["round"],order["previous"]["reason"]),(2,verdict["reason"]))
        self.assertEqual(order["previous"]["request"],ref)
        with self.assertRaises(ValueError):
            self.hand_back()
        params=(self.data,self.goal,self.engineer,digest(order),self.revision,self.notes)
        with self.assertRaises(ValueError):
            roles.submit(*params)
        (self.revision/"list.tsx").write_text("export function List() {return 'still static'}\n")
        roles.submit(*params)
        self.queue._step(self.goal)
        with self.assertRaises(ValueError):
            send_back(ref)
        self.tested=self.base/"tested-again"
        second,_=audits.inspect(*self.audit,self.source,self.tested)
        self.assertNotEqual(second,ref)
        self.log.write_text((self.tested/"list.tsx").read_text())
        send_back(second)
        self.queue._step(self.goal)
        self.assertEqual(json.loads((self.folder/"development-stop.json").read_bytes())["reason"],"rejected")
        self.assertFalse((self.folder/"meta.json").exists())
        self.assertFalse((self.folder/"order-3.json").exists())

    def test_only_approved_copy_may_start_and_no_receipts_signed_on_expiry(self):
        ref=self.pending()
        raw=(self.tested/"list.tsx").read_text()
        self.assertIn("return 'filter'",raw)
        audits.decide(*self.audit,ref,self.tested,"pass","测试夹具的返回常量符合断言",
                      ["仅确认 list.tsx 夹具的返回常量为 filter"],[self.log])
        self.queue._step(self.goal)
        self.assertTrue((self.folder/"approved-plan.json").exists())
        self.assertTrue((self.folder/"meta.json").exists())
        with self.assertRaises(ValueError):
            audits.settle(*self.audit,ref,self.tested,deadline=0)
        self.assertFalse(list((self.work/"private/review-requests").glob("*.sig")))
        self.assertFalse((self.folder/"acceptance.json").exists())
