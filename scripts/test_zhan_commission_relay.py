"""Run with python -IB scripts/test_zhan_commission_relay.py /path/to/zhan-project.

Only disposable operators, and only revision requests here. Start with the
installed release so the web server, worker, binaries and seal all match.
"""
from base64 import b64decode
import importlib.util
from pathlib import Path
import runpy
import sys
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

def fixture(name):
    path=Path(__file__).resolve().parents[1]/"backend/stage_e"/(name+".py")
    spec=importlib.util.spec_from_file_location("stage_e."+name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(__name__=="__main__","run against an explicit installed kit")
class Relay(unittest.TestCase):
    """Real loopback desktop, original queues and a separate verified installation worker."""
    def setUp(self):
        self.assertTrue(seal.intact(full=True))
        self.launched=[]
        self.on_drain=None
        start=continued_projects.Supervisor._launch
        def tracked(supervisor,item):
            self.launched.append(item.revision)
            result=start(supervisor,item)
            if isinstance(result,continued_projects.Waiting) and self.on_drain:
                self.on_drain()
            return result
        self.enterContext(patch.object(continued_projects.Supervisor,"_launch",tracked))
        self.host=progress.WorkProgress()
        self.addCleanup(self.host.doCleanups)
        self.host.setUp()
        self.t=self.host.t
        self.home=self.host.home
        self.w=self.t.w
        self.call=self.t.call
        self.t.idea()

    def delegate(self,title="名册标题"):
        self.key=self.t.create(title)
        self.data=self.t.projects[self.key][1]
        view=self.call(qa.DESK)["projectShelf"]
        self.assertTrue(view["relayWork"])
        self.assertNotIn("continueWork",view)
        self.assertEqual(self.call(OFFER),{"offer":None})
        self.gid=self.t.order()
        self.stage=self.data/"work/goals"/self.gid
        self.host.data,self.host.gid,self.host.stage=self.data,self.gid,self.stage
        self.host.wait_for("order-1.json")
        self.ticket=(self.stage/"order-1.json").read_bytes()
        self.before=project_continuation.mandates(self.data)
        offer=self.call(OFFER)["offer"]
        self.assertEqual(offer,dict(relay=True,orders=1,unfinished=1,preview=offer["preview"]))
        body=dict(session=view["session"],preview=offer["preview"])
        journal=self.w.servers[-1].stage_e.project_shelf.continuations.journal
        self.assertIsNone(journal.current(self.key))
        for invalid in (body,dict(body,relay=1),dict(body,relay=True,goal=self.gid),
                        dict(body,relay=True,preview="0"*64)):
            self.call(qa.SHELF+"/continue",invalid,status=409)
        self.assertIsNone(journal.current(self.key))
        desk=self.w.switch("continue",dict(body,relay=True),"personal")
        self.assertTrue(desk["projectShelf"]["watch"])

    def phase(self,key=None):
        result=self.call(LIST)
        self.assertEqual(result["blocked"],0)
        item,=[row for row in result["items"] if row["id"]==(key or self.key)]
        self.assertEqual(item["orders"],1)
        return item

    def wait(self,expected="waiting",key=None):
        end=monotonic()+120
        while True:
            item=self.phase(key)
            if item["phase"] not in ("queued","working") or monotonic()>end:
                self.assertEqual(item["phase"],expected,item)
                return item
            sleep(.4)

    def check(self,step,number=1):
        item,=[row for row in self.call(progress.PROGRESS)["items"] if row["id"]==self.key]
        self.assertEqual(item["phase"],"queued")
        self.assertEqual(item["progress"],dict(step=step,round=number))
        self.assertEqual(project_continuation.mandates(self.data),self.before)
        self.assertEqual((self.stage/"order-1.json").read_bytes(),self.ticket)
        self.assertFalse((self.stage/"acceptance.json").exists())
        self.assertFalse((self.stage/"approved-plan.json").exists())
        self.assertFalse((self.stage/"meta.json").exists())
        self.w.locked(self.data,False)

    def trial(self):
        self.host.publish()
        self.host.wait_for("trial-1.json")
        self.wait()
        self.check("review")

    def test_wait_release_queue_and_two_rounds(self):
        self.delegate()
        first=self.wait()
        self.check("author")
        # No arrivals across a full polling interval. No worker owns the project.
        starts=list(self.launched)
        sleep(2.4)
        self.assertEqual(self.launched,starts)
        self.assertEqual(self.phase()["phase"],"waiting")
        self.trial()
        role=engineering.Operator(self.home/"reviewer","reviewer")
        original=self.home/"before"
        tested=self.home/"tested"
        work_site.write_copy(original,{"src/title.ts":b64decode(self.w.contents[0])})
        args=(self.data,self.gid,role)
        ref,_=project_review.inspect(*args,original,tested)
        log=self.home/"checked.txt"
        actual=(tested/"src/title.ts").read_text()
        self.assertNotIn("成员列表页",actual)
        log.write_text(actual)
        project_review.decide(*args,ref,tested,"revise","标题需要标明成员列表页。",
                              ["独立读取标题"],[log])
        self.host.wait_for("order-2.json")
        self.wait()
        self.check("author",2)
        self.assertEqual(first["revision"],self.phase()["revision"])
        self.assertFalse((self.stage/"trial-2.json").exists())
        self.assertEqual(len(self.w.servers),3)

    def test_stop_then_arrival_does_not_resume(self):
        self.delegate()
        item=self.wait()
        body=dict(session=self.call(qa.DESK)["projectShelf"]["session"],id=self.key,revision=item["revision"])
        self.call(LIST+"/stop",dict(body,revision="1"*64),status=409)
        self.call(LIST+"/stop",body)
        self.wait("stopped")
        started=list(self.launched)
        self.host.publish()
        self.w.stop()
        self.w.start()
        self.wait("stopped")
        self.assertEqual(self.launched,started)
        self.assertFalse((self.stage/"trial-1.json").exists())
        self.w.switch("reopen",self.t.inspect(self.key,1),"project")
        self.host.wait_for("trial-1.json")
        self.assertEqual(project_continuation.mandates(self.data),self.before)

    def test_arrival_before_parent_records_wait_is_not_lost(self):
        # Observe the real worker's exit. Publish before its parent has been
        # able to record the idle state. This is the last possible missed wake.
        drained,resume=Event(),Event()
        def barrier():
            drained.set()
            if not resume.wait(90):
                raise AssertionError("did not release worker")
        self.on_drain=barrier
        try:
            self.delegate()
            self.assertTrue(drained.wait(90))
            self.w.locked(self.data,False)
            self.host.publish()
        finally:
            self.on_drain=None
            resume.set()
        self.host.wait_for("trial-1.json")
        self.wait()
        self.check("review")
        self.assertEqual(len(self.launched),2)

    def test_two_projects_survive_restart_and_one_withdrawal(self):
        self.delegate("名册一")
        first=self.wait()
        key,data,stage=self.key,self.data,self.stage
        self.delegate("名册二")
        self.wait(key=key)
        self.wait()
        self.assertEqual(self.launched.count(first["revision"]),1)
        self.w.stop()
        self.w.locked(data,False)
        self.w.locked(self.data,False)
        (data/"work/DEVELOPMENT_REVOKED").touch()
        self.host.publish()
        self.assertFalse((self.stage/"trial-1.json").exists())
        self.w.start()
        self.wait("attention",key)
        self.host.wait_for("trial-1.json")
        self.wait()
        self.check("review")
        self.assertFalse((stage/"trial-1.json").exists())
        self.assertEqual(len(project_continuation.mandates(data)),1)


if __name__=="__main__":
    if not sys.flags.isolated or len(sys.argv)<2:
        raise SystemExit(__doc__)
    root=Path(sys.argv.pop(1)).resolve(strict=True)
    app=runpy.run_path(str(root/"start.py"))
    seal=app["boot"]()
    from stage_e import continued_projects, engineering, project_continuation, work_site
    from stage_e.planner import REPO
    from verification import project_review
    assert REPO==seal.root==root
    print("installed",seal.identity(),flush=True)
    loop=fixture("test_workspace_switch")
    loop.WorkspaceSwitch.installed=(app,seal)
    qa=fixture("test_idea_authority_qa")
    progress=fixture("test_pending_progress")
    OFFER=qa.SHELF+"/continuation"
    LIST=qa.SHELF+"/continuations"
    unittest.main(verbosity=2)
