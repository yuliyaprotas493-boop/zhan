"""python -IB scripts/test_zhan_wording.py /path/to/zhan-project

Verify that real mounted desks only preserve the explicit requirement.
All discussion identities and all project data are temporary.
"""
from pathlib import Path
import runpy
import sys
from unittest import TestCase
import unittest

WORDS=dict(before="旧称",after="新称")
ORIGINAL="帮我把安装说明里拗口的叫法换掉，其他内容不动。"
RULE="把“旧称”改成“新称”"


@unittest.skipUnless(__name__=="__main__","requires an installed project")
class PersonalWords(TestCase):
    def setUp(self):
        self.qa=q=qa.FollowUps()
        self.addCleanup(q.doCleanups)
        q.setUp()
        self.call=q.call

    def test_create_revise_conflicts_and_replays(self):
        first=dict(requestId="fresh-words",wording=WORDS)
        before=self.call(qa.SHELF)
        made=self.call(qa.IDEAS,first)
        self.assertEqual(self.call(qa.IDEAS,first),made)
        self.assertEqual((made["text"],made["original"],made["revision"]),(RULE,RULE,1))
        self.assertEqual(len(made["history"]),1)
        self.assertTrue(made["textRevisionReady"])
        self.assertIs(made["actionAllowed"],False)
        natural=self.qa.idea(ORIGINAL)
        self.assertNotIn("textRevisionReady",natural)
        path=qa.IDEAS+"/"+natural["id"]
        command=dict(requestId="named-fields",expectedRevision=1,wording=WORDS)
        revised=self.call(path+"/events",command)
        self.assertEqual(revised["original"],ORIGINAL)
        self.assertEqual([(e["kind"],e["text"]) for e in revised["history"]],
                         [("create",ORIGINAL),("revise",RULE)])
        self.assertEqual((revised["revision"],revised["text"],revised["actionAllowed"]),(2,RULE,False))
        self.assertTrue(revised["textRevisionReady"])
        self.assertEqual(self.call(path+"/events",command),revised)
        for updates in (dict(requestId="stale"),dict(wording=dict(WORDS,after="改口")),
                        dict(requestId="later",expectedRevision=2)):
            self.call(path+"/events",command|updates,status=409)
        self.assertEqual(self.call(path),revised)
        self.assertEqual(self.call(qa.SHELF),before)

    def test_no_hidden_draft_no_override_no_condition_guess(self):
        q=self.qa
        starter=q.idea("只改第一行，别碰其他行。")
        enabled=q.idea(RULE)
        private=self.call(qa.IDEAS,dict(requestId="hidden",text=ORIGINAL,hidePreview=True))
        altered=q.change(q.idea("比较不同叫法"),"option",option="原词")
        held=q.change(q.idea("请等一下"),"pause")
        removed=q.change(q.idea("停止改词"),"withdraw")
        self.assertNotIn("textRevisionReady",starter)
        for n,note in enumerate((enabled,private,altered,held,removed)):
            path=qa.IDEAS+"/"+note["id"]
            self.call(path+"/events",dict(requestId=f"invalid-{n}",expectedRevision=note["revision"],
                      wording=dict(WORDS,after="其他")),status=409)
            if note is not removed:
                self.assertEqual(self.call(path),note)
        before=self.call(qa.IDEAS)
        for n,fields in enumerate((dict(wording=None),
                dict(wording=WORDS,hidePreview=True),dict(wording=WORDS,text=ORIGINAL),
                dict(wording=dict(WORDS,after="新词”但只改一处")))):
            self.call(qa.IDEAS,dict(requestId=f"bad-{n}",**fields),status=409)
        for count,change in enumerate(("请保密","仅自己可见的窗口")):
            body=dict(requestId=f"private-{count}",wording=dict(WORDS,after=change))
            response=self.call(qa.IDEAS,body,status=400)
            self.assertEqual(response,dict(error="privateWording",actionAllowed=False))
            target=qa.IDEAS+"/"+starter["id"]
            response=self.call(target+"/events",dict(body,expectedRevision=1),status=400)
            self.assertEqual(response,dict(error="privateWording",actionAllowed=False))
            self.assertEqual(self.call(target),starter)
        self.assertEqual(before,self.call(qa.IDEAS))


if __name__=="__main__":
    if not sys.flags.isolated or len(sys.argv)<2:
        raise SystemExit(__doc__)
    root=Path(sys.argv.pop(1)).resolve(strict=True)
    app=runpy.run_path(str(root/"start.py"))
    seal=app["boot"]()
    from stage_e.planner import REPO
    assert REPO==seal.root==root
    print("installed",seal.identity(),flush=True)
    fixture=runpy.run_path(str(Path(__file__).with_name("test_zhan_commission_relay.py")))["fixture"]
    loop=fixture("test_workspace_switch")
    loop.WorkspaceSwitch.installed=(app,seal)
    qa=fixture("test_idea_authority_qa")
    unittest.main(verbosity=2)
