"""Offline admission tests. No private key, model inference, work results or approval."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal, digest
from .development import Development, OBJECTIVE, configuration
from .local_project import open_project, _publish
from .offline_inference import decode, profile, request
from .office import bind_office, bind_discussions
from .project_routes import dispatch

ASSETS = os.environ.get("ZHAN_TEST_ENGINE")
PREFIX = "/api/stage-e"


class DevelopmentAdmission(TestCase):
    def setUp(self):
        self.assets = ASSETS
        if not self.assets:
            # Admission has no dependence on model output. Use the small file
            # verification fixture on checkouts without the optional weights.
            from .test_offline_assets import AssetsTests
            fixture = AssetsTests()
            self.addCleanup(fixture.doCleanups)
            fixture.setUp()
            self.assets = fixture.root
        d = Path(self.enterContext(TemporaryDirectory()))
        self.p, self.org, self.root = d/"src", d/"org", d/"work"
        self.p.mkdir()
        (self.p/"view.ts").write_text("export const theme = 'light'\n")
        self.reviewer = dict(member="quality", instance="observer", family="manual", public_key="11"*32)
        self.config = configuration(self.assets,self.reviewer,2)
        self.open()
        self.addCleanup(lambda: self.host.close())
        self.body = {"text":"让正文在夜间更容易看清。", "requestId":"intent-001"}

    def open(self):
        first = not (self.root/"order.json").exists()
        h = self.host = open_project(self.root, self.p, OBJECTIVE, organization=self.org, development=self.config)
        h.trusted_reviewer = self.reviewer
        h.rehearsal = False
        h.approved_objective = None
        auth = dict(reviewer=self.reviewer, manageSeats=h.scope, deliberations=h.scope, rehearsal=False,
                    development=dict(scope=h.scope,policy=self.config))
        _publish(self.root/"authority.json",auth)
        bind_office(h,auth)
        bind_discussions(h,auth,create=first)
        self.manager = Development(h, auth, self.assets, create=first)
        self.manager.queue.publish = lambda event: None

    def send(self, **overrides):
        return dispatch(self.host, PREFIX+"/goals", dict(self.body, **overrides))

    def test_no_model_call_from_intake_read_or_replay(self):
        with patch("stage_e.proposal_call.generate",side_effect=AssertionError("no inference permitted")):
            code, view, _ = self.send()
            self.assertEqual(code,200)
            gid = view["id"]
            self.assertEqual(view["development"]["original"], self.body["text"])
            self.assertEqual(view["development"]["phase"], "queued")
            self.assertEqual(len(view["development"]["roles"]),7)
            self.assertFalse(view["projectDelivery"]["verified"])
            self.assertFalse(view["projectDelivery"]["accepted"])
            self.assertEqual(dispatch(self.host, PREFIX+"/workspaces")[1]["development"]["files"],1)
            self.assertEqual(self.send()[1]["id"],gid)
            self.assertEqual(self.send(text="另一任务")[0],409)
            self.host.close()
            self.open()
            self.assertEqual(self.send()[1]["id"],gid)
            self.assertEqual(self.host.view(gid)["development"]["calls"],[])
            self.assertFalse((self.host.root/"units").exists())
            self.assertEqual((self.p/"view.ts").read_text(),"export const theme = 'light'\n")

    def test_direct_plan_and_client_overrides_denied(self):
        for k in ("approval","confirmation","jobs","model","reviewer","projectPlanRef","liveDispatch"):
            self.assertEqual(self.send(**{k:"untrusted"})[0],403)
        self.assertEqual(dispatch(self.host,PREFIX+"/goals",
                     dict(requestId="direct",projectPlanRef=self.host.roster_ref))[0],403)
        self.assertRaises(Refusal,self.host.submit,self.host.roster_ref,request_id="direct")
        self.assertEqual(self.send(text="x"*1025)[0],409)
        self.assertEqual(dispatch(self.host,PREFIX+"/workspaces")[1]["workspaces"],[])

    def test_discussion_is_not_an_order(self):
        code,note,_ = dispatch(self.host,PREFIX+"/deliberations",self.body)
        self.assertEqual(code,200)
        self.assertFalse(note["actionAllowed"])
        self.assertEqual(dispatch(self.host,PREFIX+"/workspaces")[1]["workspaces"],[])
        self.assertTrue(self.manager.queue.pending.empty())

    def test_revoke_and_pause(self):
        code, v, _ = self.send()
        self.assertEqual(code,200)
        gid = v["id"]
        record = self.manager.mandate(gid)
        self.assertTrue(self.host.control(gid,"pause")["paused"])
        self.assertFalse(self.manager.current(record))
        self.assertRaises(ValueError,self.host.control,gid,"pause")
        self.manager.queue._step(gid)
        self.assertFalse((self.manager.wb.gdir(gid)/"requested-1.json").exists())
        self.assertFalse(self.host.control(gid,"resume")["paused"])
        self.assertTrue(self.manager.current(record))
        (self.root/"DEVELOPMENT_REVOKED").touch()
        self.assertEqual(self.send()[0],403)
        self.assertRaises(Refusal,self.manager.queue._step,gid)

    def test_unlinked_checkpoint_cannot_resend(self):
        _, view, _ = self.send()
        gid = view["id"]
        m = self.manager.mandate(gid)
        folder = self.manager.wb.gdir(gid)
        _publish(folder/"requested-1.json",dict(at=1,mandate=digest(m)))
        (folder/"proposal-1-1").mkdir()
        with patch("stage_e.proposal_call.generate",side_effect=AssertionError("no inference permitted")):
            self.assertRaises(Refusal,self.manager.queue._step,gid)
            self.assertFalse((folder/"proposal-1.json").exists())

    def test_changed_input_and_malformed_intent_cannot_advance(self):
        _, view, _ = self.send()
        gid = view["id"]
        (self.p/"view.ts").write_text("changed")
        self.assertRaises(Refusal,self.manager.queue._step,gid)
        (self.manager.wb.gdir(gid)/"mandate.json").write_text(json.dumps(self.host.roster_ref))
        self.assertNotEqual(dispatch(self.host,PREFIX+"/workspaces/"+gid)[0],200)

    def test_role_vacancy_prevents_any_dispatch(self):
        from members.office import office, change_office
        from members.studio import team
        reg = self.manager.registry
        member = team(reg)["engineering"]["holder"]
        version = office(reg, member)["version"]
        change_office(reg, member, dict(action="pause",version=version,requestId="pause-1"), authorize=self.manager.check)
        self.assertEqual(self.send()[0],403)
        self.assertTrue(self.manager.queue.pending.empty())

    def test_no_change_to_bound_budget(self):
        self.host.close()
        with self.assertRaises(Refusal):
            open_project(self.root, self.p, OBJECTIVE, organization=self.org,
                         development=configuration(self.assets,self.reviewer,3))
        self.open()

    def test_new_tab_same_goal_keeps_unknown_result_fenced(self):
        _, view, _ = self.send()
        gid = view["id"]
        with patch("stage_e.proposal_call.generate", side_effect=TimeoutError("lost response")) as boundary:
            self.manager.queue.pending.put(None)
            self.manager.queue._run()
            self.assertEqual(boundary.call_count,1)
            stop = json.loads((self.manager.wb.gdir(gid)/"development-stop.json").read_bytes())
            self.assertEqual(stop["reason"],"unknown")
            self.host.close()
            self.open()
            other = self.send(requestId="another-tab")
            self.assertEqual(other[1]["id"],gid)
            self.assertEqual(other[1]["status"],"blocked")
            self.assertEqual(self.send(requestId="another-tab",text="不相同的愿望")[0],409)
            self.manager.queue._step(gid)
            self.assertEqual(boundary.call_count,1)

    def test_restart_after_commit_recovers_bound_goal_without_new_order(self):
        with patch("stage_e.development_intake._project", side_effect=OSError("interrupted publication")):
            self.assertEqual(self.send()[0],503)
        self.assertTrue(self.manager.queue.pending.empty())
        self.host.close()
        self.open()
        rows = dispatch(self.host, PREFIX+"/workspaces")[1]["workspaces"]
        self.assertEqual(len(rows),1)
        original, replay = self.send(), self.send(requestId="new-tab-1")
        self.assertEqual((original[1]["id"],replay[1]["id"]),(rows[0]["id"],)*2)
        self.assertFalse((self.host.root/"units").exists())

    def test_resume_same_term_but_reappointment_does_not_inherit_old_work(self):
        from members.office import office, change_office
        from members.studio import team
        reg = self.manager.registry
        member = team(reg)["engineering"]["holder"]
        def change(action,**kw):
            version = office(reg,member)["version"]
            change_office(reg,member,dict(action=action,version=version,requestId="order-"+action,**kw),
                          authorize=self.manager.check)
        gid = self.send()[1]["id"]
        m = self.manager.mandate(gid)
        change("pause")
        q = self.manager.queue
        q._step(q.pending.get_nowait())
        self.assertIn(gid,q.suspended)
        change("resume")
        q.scan()
        self.assertEqual(gid,q.pending.get_nowait())
        self.assertTrue(self.manager.current(m))
        change("release")
        change("appoint", seatId="core.engineering")
        self.assertFalse(self.manager.current(m))
        self.host.close()
        self.open()
        self.assertFalse(self.manager.current(m))
        self.assertEqual(self.host.view(gid)["development"]["phase"],"blocked")


class InferenceFormat(TestCase):
    def test_template_is_pinned_to_engine(self):
        from .offline_assets import CODER_FINGERPRINT
        req = request("系统","原话",{"type":"object"},8,engine=CODER_FINGERPRINT)
        self.assertTrue(req["prompt"].endswith("<|im_start|>assistant\n"))
        self.assertNotIn("<think>",req["prompt"])
        self.assertRaises(ValueError,request,"系统","原话",{"type":"object"},8,engine="unpinned")

    def test_exact_object_and_generation_limits(self):
        self.assertEqual(decode('{"x":1} [end of text]'), {"x":1})
        for malformed in ('{}{}','{"x":1,"x":2}', '{"x":1', '[]', '{"x":NaN}'):
            self.assertRaises(ValueError,decode,malformed)
        for count in (-1,0,True,769):
            self.assertRaises(ValueError,request,"text","value",{"type":"object"},count)

    def test_invalid_accounting_is_never_zero(self):
        for bad in ("", "common_perf_print: total time = 20.1 ms / 25 tokens",
                    "common_perf_print: total time = 1 ms / 5000 tokens\n"
                    "common_perf_print: prompt eval time = 1 ms / 20 tokens"):
            self.assertRaises(RuntimeError,profile,bad)
