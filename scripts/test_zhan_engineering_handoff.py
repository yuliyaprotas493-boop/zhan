"""python -IB scripts/test_zhan_engineering_handoff.py /path/to/zhan-project

Exercise only temporary owner/role directories in a verified installation.
Start the actual desktop and use its loopback API. No model, verdict or sign-off.
"""
import base64
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch


@unittest.skipUnless(__name__=="__main__","run against an explicit installed kit")
class EngineeringHandoff(unittest.TestCase):
    def setUp(self):
        self.assertTrue(seal.intact(full=True))
        t=self.t=qa.FollowUps()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.w=t.w
        self.call=t.call
        self.note=t.idea(qa.OTHER)

    def selection(self, note=None):
        info=self.call(qa.DESK)["projectShelf"]
        self.assertEqual(info["mode"],"personal")
        self.assertTrue(info["delegate"])
        note=note or self.note
        return dict(session=info["session"],topicId=note["id"],revision=note["revision"])

    def prepare(self):
        body=dict(self.selection(),form=self.w.form)
        offer=self.call(PATH+"prepare",body)
        self.assertIs(offer["creating"],True)
        self.assertEqual(offer["text"],self.note["text"])
        project=offer["project"]
        self.assertEqual(project["remaining"],project["orders"])
        return project["id"],dict(body,preview=project["preview"],contents=self.w.contents)

    def give(self,verb,body):
        desk=self.w.switch(PATH.removeprefix(qa.SHELF+"/")+verb,body,"project")
        info=desk["projectShelf"]
        self.assertTrue(info["relayWork"])
        self.assertEqual([r["id"] for r in desk["workspaces"]],[info["focusGoal"]])
        self.t.check_goal(info["focusGoal"],self.note["text"])
        return info["focusGoal"]

    def test_creation_and_cold_retry_spend_one_slot(self):
        key,body=self.prepare()
        self.assertEqual(self.call(qa.SHELF)["items"],[])
        self.assertEqual(self.call(PATH+"projects",self.selection())["items"],[])
        # Neither the normal create token nor the new one grants the other operation.
        _,plain=self.w.preview()
        self.call(PATH+"create",dict(body,preview=plain["preview"]),status=409)
        self.call(qa.SHELF+"/create",dict(plain,preview=body["preview"]),status=409)
        self.call(PATH+"create",dict(body,contents=["dGVzdA=="]),status=409)
        self.assertEqual(self.call(qa.SHELF)["items"],[])
        goal=self.give("create",body)
        self.t.back()
        self.w.stop()
        self.w.start()
        self.call(PATH+"create",body,status=409)
        self.t.inspect(key,1)
        current=self.selection()
        row,=self.call(PATH+"projects",current)["items"]
        self.assertEqual((row["remaining"],row["assigned"]),(1,True))
        self.call(PATH+"preview",dict(current,id=key),status=409)
        self.assertEqual(self.call(qa.IDEAS+"/"+self.note["id"]),self.note)
        _,reopen=self.w.inspect(key)
        desk=self.w.switch("reopen",reopen,"project")
        self.assertEqual([r["id"] for r in desk["workspaces"]],[goal])
        self.assertNotIn("focusGoal",desk["projectShelf"])

    def test_choices_do_not_load_other_sources_or_carry_an_old_revision(self):
        first=self.t.create("成员名册")
        self.t.back()
        other=self.t.create("不相关项目")
        self.t.back()
        roots=[self.t.projects[k][1]/"samples" for k in (first,other)]
        seen=set()
        read,materials=project_shelf.read,engineering.materials
        def watch(path,*args,**kwargs):
            seen.update(i for i,root in enumerate(roots) if path.is_relative_to(root))
            return read(path,*args,**kwargs)
        def inspect(path,*args,**kwargs):
            seen.update(i for i,root in enumerate(roots) if path==root)
            return materials(path,*args,**kwargs)
        with patch.object(project_shelf,"read",watch),patch.object(engineering,"materials",inspect):
            source=self.selection()
            choices=self.call(PATH+"projects",source)
            self.assertEqual({r["id"] for r in choices["items"]},{first,other})
            self.assertEqual(seen,set())
            offer=self.call(PATH+"preview",dict(source,id=first))
            self.assertIs(offer["creating"],False)
            self.assertEqual(seen,{0})
        request=dict(source,id=first,preview=offer["project"]["preview"])
        self.t.change(self.note,"revise",text=qa.ASK)
        self.call(PATH+"open",request,status=409)
        for key in (first,other):
            self.t.inspect(key,2)

    def test_interrupted_after_creation_preserves_project_without_a_grant_to_resend(self):
        key,body=self.prepare()
        with patch.object(personal_intake._Connection,"handoff",side_effect=OSError("interrupted")):
            desk=self.w.switch("commissions/engineering/create",body,"personal")
        self.assertTrue(desk["projectShelf"]["unavailable"])
        self.t.inspect(key,2)
        self.assertFalse(self.call(qa.FOLLOW)["items"])
        self.call(PATH+"create",body,status=409)
        fresh=dict(self.selection(),id=key)
        preview=self.call(PATH+"preview",fresh)["project"]["preview"]
        self.give("open",dict(fresh,preview=preview))
        self.t.back()
        self.t.inspect(key,1)

    def test_large_source_is_accepted_only_by_the_import_route(self):
        raw=b"// source line\n"*73000
        self.w.form["files"]=[dict(path="source.ts",size=len(raw),sha256=sha256(raw).hexdigest())]
        self.w.contents=[base64.b64encode(raw).decode("ascii")]
        key,body=self.prepare()
        # The non-import endpoint rejects the length before reading any data.
        # Read that response before writing, rather than racing the server close.
        length=len(json.dumps(body).encode())
        self.assertGreater(length,1_000_000)
        with closing(HTTPConnection("127.0.0.1",self.w.port,timeout=10)) as http:
            http.request("POST",loop.PREFIX+PATH+"open",headers={
                "Origin":f"http://127.0.0.1:{self.w.port}","Cookie":self.w.cookie,
                "Content-Type":"application/json","Content-Length":str(length)})
            with http.getresponse() as response:
                self.assertEqual(response.status,400)
                self.assertNotIn("launch",json.loads(response.read()))
        self.assertEqual(self.call(qa.SHELF)["items"],[])
        self.give("create",body)
        self.t.back()
        self.t.inspect(key,1)

    def test_revocation_between_preview_and_handoff(self):
        key=self.t.create()
        self.t.back()
        data=self.t.projects[key][1]
        candidate=dict(self.selection(),id=key)
        preview=self.call(PATH+"preview",candidate)["project"]["preview"]
        (data/"work/DEVELOPMENT_REVOKED").touch()
        self.call(PATH+"open",dict(candidate,preview=preview),status=409)
        self.assertEqual(list((data/"work/goals").glob("g-*")),[])
        self.assertEqual(self.call(PATH+"projects",self.selection()),dict(items=[],blocked=1))


if __name__=="__main__":
    if not sys.flags.isolated or len(sys.argv)<2:
        raise SystemExit(__doc__)
    root=Path(sys.argv.pop(1)).resolve(strict=True)
    app=runpy.run_path(str(root/"start.py"))
    seal=app["boot"]()
    from stage_e import personal_intake,engineering,project_shelf
    from stage_e.planner import REPO
    assert REPO==seal.root==root
    print("installed",seal.identity(),flush=True)
    fixture=runpy.run_path(str(Path(__file__).with_name("test_zhan_commission_relay.py")))["fixture"]
    loop=fixture("test_workspace_switch")
    loop.WorkspaceSwitch.installed=(app,seal)
    qa=fixture("test_idea_authority_qa")
    PATH=qa.SHELF+"/commissions/engineering/"
    unittest.main(verbosity=2)
