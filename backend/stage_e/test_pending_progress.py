"""Owner view of a genuine but disposable ordinary project. No real signoff or model."""
from base64 import b64decode
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import digest
from verification import project_review
from . import engineering, test_idea_authority_qa as qa, work_site

PROGRESS = qa.FOLLOW + "?view=progress"


class WorkProgress(TestCase):
    def setUp(self):
        self.t = qa.FollowUps()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.home = self.t.w.home

    def wait_for(self, name):
        path = self.stage/name
        until = monotonic()+45
        while not path.is_file() and monotonic()<until:
            sleep(.05)
        self.assertTrue(path.is_file(),name)

    def first(self):
        self.note = self.t.idea()
        self.key = self.t.create("名册标题")
        self.gid = self.t.order()
        self.data = self.t.projects[self.key][1]
        self.stage = self.data/"work/goals"/self.gid
        self.wait_for("order-1.json")
        self.t.back()

    def step(self, name, number=1):
        before=self.t.snapshot(self.key)
        old,=self.t.follow((self.key,self.note,False,"recorded"))
        response=self.t.call(PROGRESS)
        self.assertEqual(response["blocked"],0)
        item,=response["items"]
        self.assertEqual(set(item),qa.FIELDS|{"progress"})
        self.assertEqual(item["link"],old)
        self.assertEqual(item.pop("progress"),dict(step=name,round=number))
        self.assertEqual(response,self.t.call(qa.FOLLOW))
        label={"author":"等待工程作者","candidate":"工程回件待核对","review":"等待独审",
               "reviewReply":"独审材料待核对","reviewIssue":"独审交回材料需复核"}[name]
        self.assertEqual(self.t.w.launcher["orders"](self.data),dict(limit=2,goals=[
            dict(goal=self.gid,stage=label+f" · 第 {number} 轮")]))
        self.assertEqual(self.t.snapshot(self.key),before)

    def publish(self):
        role=engineering.Operator(self.home/"engineer","engineer")
        target=self.home/"working-copy"
        order=engineering.checkout(self.data,self.gid,role,target)
        (target/"src/title.ts").write_text("export const title = '成员列表';\n")
        notes=dict(understanding="按要求调整标题",rationale="旧标题不是中文",acceptance=["标题显示成员列表"])
        engineering.submit(self.data,self.gid,role,digest(order),target,notes)
        return self.data/"work/private/engineering-requests"/(digest(order)+".candidate")

    def trial(self):
        self.t.w.switch("reopen",self.t.inspect(self.key,1),"project")
        self.wait_for("trial-1.json")
        self.t.back()

    def blocked(self):
        self.assertEqual(self.t.call(PROGRESS),dict(items=[],blocked=1))
        self.assertFalse((self.stage/"acceptance.json").exists())

    def test_only_public_step_and_round_and_no_grant(self):
        self.first()
        self.step("author")
        self.t.call(PROGRESS,authenticated=False,status=403)
        self.t.call(PROGRESS+"&view=wrong",status=400)
        self.t.call(PROGRESS+"&goal="+self.gid,status=400)
        self.t.call(qa.FOLLOW+"?view=raw",status=400)
        with work_site.command(self.data,self.gid,exclusive=True):
            self.blocked()
        self.step("author")
        candidate=self.publish()
        self.step("candidate")
        original=candidate.read_bytes()
        candidate.write_bytes(original.replace("成员列表".encode(),"不符标题".encode()))
        self.assertNotEqual(original,candidate.read_bytes())
        self.blocked()
        candidate.write_bytes(original)
        self.step("candidate")
        self.trial()
        self.step("review")
        pointer=self.stage/"trial-1.json"
        raw=pointer.read_bytes()
        pointer.write_bytes(b'"'+b'0'*64+b'"')
        self.blocked()
        pointer.write_bytes(raw)
        self.step("review")
        (self.data/"work/DEVELOPMENT_REVOKED").touch()
        self.blocked()

    def test_revocation_during_read_wins(self):
        self.first()
        original=work_site.Site.pending_progress
        def withdraw(site):
            row=original(site)
            (site.work/"GOVERNANCE_REVOKED").touch()
            return row
        with patch.object(work_site.Site,"pending_progress",withdraw):
            self.blocked()

    def test_an_active_writer_does_not_hide_sibling_orders(self):
        one,two=self.t.idea(),self.t.idea(qa.OTHER)
        key=self.t.create("双工单")
        data=self.t.projects[key][1]
        a,b=self.t.order(),self.t.order(qa.OTHER)
        for gid in (a,b):
            self.stage=data/"work/goals"/gid
            self.wait_for("order-1.json")
        self.t.back()
        initial=self.t.call(PROGRESS)
        self.assertEqual(initial["blocked"],0)
        self.assertEqual({row["topicId"] for row in initial["items"]},{one["id"],two["id"]})
        with work_site.command(data,a,exclusive=True):
            visible=[row for row in initial["items"] if row["topicId"]==two["id"]]
            self.assertEqual(self.t.call(PROGRESS),dict(items=visible,blocked=1))
            with work_site.command(data,b,exclusive=True):
                self.assertEqual(self.t.call(PROGRESS),dict(items=[],blocked=1))
        self.assertEqual(self.t.call(PROGRESS),initial)

    def test_revision_requires_verified_previous_trial(self):
        self.first()
        self.publish()
        self.trial()
        operator=engineering.Operator(self.home/"reviewer","reviewer")
        tested=self.home/"tested"
        args=(self.data,self.gid,operator)
        # The reviewer's original is the initial fixture, apart from the
        # project, its work area, the author's copy and both role directories.
        original=self.home/"independent-original"
        work_site.write_copy(original,{"src/title.ts":b64decode(self.t.w.contents[0])})
        ref,_=project_review.inspect(*args,original,tested)
        # This fixture deliberately requests a second version, never a pass.
        actual=(tested/"src/title.ts").read_text()
        self.assertNotIn("成员列表页",actual)
        log=self.home/"observed.txt"
        log.write_text(actual)
        project_review.decide(*args,ref,tested,"revise","还需要说明这是成员列表页。",
                              ["核对页面标题"],[log])
        self.step("reviewReply")
        evidence=self.data/"work/private/trial-requests"/(ref+".evidence")
        saved=evidence.read_bytes()
        evidence.unlink()
        self.step("reviewIssue")
        evidence.write_bytes(b"{}")
        self.step("reviewIssue")
        evidence.write_bytes(saved)
        self.step("reviewReply")
        self.t.w.switch("reopen",self.t.inspect(self.key,1),"project")
        self.wait_for("order-2.json")
        self.t.back()
        self.step("author",2)
        evidence.write_bytes(b"{}")
        self.blocked()
