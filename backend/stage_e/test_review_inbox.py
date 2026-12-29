"""Receipt of real engineering samples in a disposable project. No positive verdict."""
from base64 import b64decode
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from verification import project_review, review_inbox
from . import engineering, test_pending_progress as progress, work_order, work_site


class Receiving(TestCase):
    def setUp(self):
        self.p=p=progress.WorkProgress()
        self.addCleanup(p.doCleanups)
        p.setUp()
        p.first()
        self.operator=engineering.Operator(p.home/"reviewer","reviewer")
        self.originals=p.home/"originals"
        work_site.write_copy(self.originals,{"src/title.ts":b64decode(p.t.w.contents[0])})
        self.box=p.home/"review-inbox"
        self.box.mkdir(mode=0o700)
        self.queue=p.data/"work/private/trial-requests"

    def receive(self,*,wait=0):
        row,=review_inbox.receive(self.p.data,self.operator,self.originals,self.box,
                                  goal=self.p.gid,wait=wait)["orders"]
        self.assertEqual(row["goal"],self.p.gid)
        return row

    def trial(self):
        self.p.publish()
        self.p.trial()
        self.ref=json.loads((self.p.stage/"trial-1.json").read_bytes())
        self.target=self.box/self.ref
        self.local=self.operator.home/self.ref
        self.sent=self.queue/(self.ref+".received")

    def unchanged(self):
        p=self.p
        with closing(sqlite3.connect((p.stage.parent/".requests.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            for name,expected in (("development_orders",1),("requests",1),("development_returns",0)):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+name).fetchone(),(expected,))
        self.assertFalse(any((p.stage/name).exists() for name in
                             ("approved-plan.json","acceptance.json","meta.json","decision-1.json")))
        self.assertFalse(any(self.queue.glob("*.decision")))

    def test_two_interruptions_reuse_exact_copy_and_local_acknowledgment(self):
        self.assertEqual(self.receive()["status"],"waiting")
        self.trial()
        publish=review_inbox.publish_once
        def stop_at(target):
            def publish_or_stop(path,raw):
                if path==target:
                    raise OSError("publication interrupted")
                publish(path,raw)
            with patch.object(review_inbox,"publish_once",side_effect=publish_or_stop):
                self.assertEqual(self.receive()["status"],"attention")
            self.p.step("review")
            self.unchanged()

        stop_at(self.local/"trial.json")
        inode=self.target.stat().st_ino
        stop_at(self.sent)
        private=self.local/"received.json"
        original=private.read_bytes()
        with patch.object(self.operator,"authorize",side_effect=AssertionError("duplicate signing")):
            self.assertEqual(self.receive()["status"],"received")
            status=self.receive()
            self.assertEqual(status,dict(goal=self.p.gid,round=1,status="existing",trial=self.ref))
        self.assertEqual(self.target.stat().st_ino,inode)
        self.assertEqual(self.sent.read_bytes(),original)
        self.assertEqual(private.read_bytes(),original)
        self.assertNotIn(str(self.box).encode(),original)
        self.assertEqual(json.loads(original)["record"]["protocol"],work_order.RECEIVED)
        self.assertEqual(self.p.t.call(progress.PROGRESS)["items"][0]["progress"],
                         dict(step="reviewReceived",round=1))
        self.assertEqual(self.p.t.w.launcher["orders"](self.p.data)["goals"][0]["stage"],
                         "独审方已接件，等待实测 · 第 1 轮")
        self.unchanged()

    def test_stop_during_copy_and_wrong_source_leave_no_delivery(self):
        self.trial()
        write=review_inbox.write_copy
        stop=self.operator.home/"STOP"
        def intercept(target,files,*,prepared,before_publish):
            def withdraw():
                stop.touch()
                before_publish()
            write(target,files,prepared=prepared,before_publish=withdraw)
        with patch.object(review_inbox,"write_copy",side_effect=intercept):
            self.assertEqual(self.receive()["status"],"attention")
        self.assertTrue(stop.is_file())
        self.assertFalse(any(self.box.iterdir()))
        self.assertFalse(self.sent.exists() or (self.local/"trial.json").exists())
        stop.unlink()
        (self.originals/"src/title.ts").write_text("changed")
        with self.assertRaises(ValueError):
            self.receive()
        self.assertFalse(self.sent.exists() or self.target.exists())
        self.unchanged()

    def test_later_round_and_unresolved_or_partial_work_fence_delivery(self):
        self.trial()
        item,=review_inbox._snapshot(self.p.data,None,2)
        # No invented model record or verdict. Even a path not yet containing
        # a readable assignment or decision must veto material delivery.
        for suffix in (*work_order.REVIEW_NOTICES,".decision",".evidence"):
            path=self.queue/(self.ref+suffix)
            path.touch()
            try:
                self.assertEqual(self.receive()["status"],"skipped",suffix)
            finally:
                path.unlink()
        self.assertFalse(self.sent.exists() or self.target.exists())
        self.unchanged()
        self.assertEqual(self.receive()["status"],"received")
        text=(self.target/"src/title.ts").read_text()
        self.assertNotIn("成员列表页",text)
        log=self.p.home/"observed.txt"
        log.write_text(text)
        project_review.decide(self.p.data,self.p.gid,self.operator,self.ref,self.target,
                              "revise","标题没有写明成员列表页。",["核对标题"],[log])
        self.p.step("reviewReply")
        self.p.t.w.switch("reopen",self.p.t.inspect(self.p.key,1),"project")
        self.p.wait_for("order-2.json")
        self.p.t.back()
        self.p.step("author",2)
        old=review_inbox._check(self.p.data,self.operator,self.originals,self.box,item)
        self.assertEqual(old["status"],"skipped")
        self.assertEqual(self.receive(),dict(goal=self.p.gid,round=2,status="waiting"))
        self.assertEqual(list(self.box.iterdir()),[self.target])

    def test_missing_copy_and_mismatched_receipt_require_reconciliation(self):
        self.trial()
        self.assertEqual(self.receive()["status"],"received")
        raw=self.sent.read_bytes()
        receipt=json.loads(raw)
        receipt["record"]["round"]=2
        self.sent.write_bytes(work_order.encoded(receipt))
        self.p.blocked()
        self.assertEqual(self.receive()["status"],"attention")
        self.sent.write_bytes(raw)
        self.target.rename(self.p.home/"stored-elsewhere")
        self.assertEqual(self.receive()["status"],"attention")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.sent.read_bytes(),raw)
        self.unchanged()

    def test_receiver_killed_either_side_of_directory_publish(self):
        self.trial()
        for point in ("partial","before","after"):
            result=subprocess.run([sys.executable,"-B","-c",_CUT,str(self.p.data),
                  str(self.operator.home),str(self.originals),str(self.box),self.p.gid,point,self.ref],
                  capture_output=True,timeout=60)
            self.assertEqual(result.returncode,71,result.stderr[-750:])
            self.assertEqual(self.target.exists(),point=="after")
            self.assertFalse(self.sent.exists() or (self.local/"trial.json").exists())
            if point=="partial":
                stage,=self.box.iterdir()
                self.assertEqual((stage/"src/title.ts").stat().st_size,3)
            elif point=="before":
                self.assertEqual(list(self.box.iterdir()),[stage])
                prepared=stage.stat().st_ino
            else:
                self.assertEqual(self.target.stat().st_ino,prepared)
        moved=self.p.home/"moved-before-private-trial"
        self.target.rename(moved)
        self.assertEqual(self.receive()["status"],"attention")
        self.assertFalse(any(self.box.iterdir()))
        self.assertFalse(self.sent.exists())
        moved.rename(self.target)
        inode=self.target.stat().st_ino
        self.assertEqual(self.receive()["status"],"received")
        self.assertEqual(list(self.box.iterdir()),[self.target])
        self.assertEqual(self.target.stat().st_ino,inode)
        self.unchanged()

    def test_material_changed_after_local_attestation(self):
        self.trial()
        publish=review_inbox.publish_once
        for file in (self.originals/"src/title.ts",self.target/"src/title.ts"):
            def interrupt(path,raw):
                publish(path,raw)
                if path==self.local/"received.json":
                    original.append(file.read_bytes())
                    file.write_bytes(b"changed after local signature\n")
            original=[]
            with patch.object(review_inbox,"publish_once",side_effect=interrupt):
                self.assertEqual(self.receive()["status"],"attention")
            self.assertFalse(self.sent.exists())
            file.write_bytes(original[0])
        self.assertEqual(self.receive()["status"],"received")
        self.assertEqual(self.sent.read_bytes(),(self.local/"received.json").read_bytes())
        self.unchanged()

    def test_rename_error_keeps_the_only_prepared_copy_for_recovery(self):
        self.trial()
        from . import local_project
        rename=local_project._rename_new
        def error(src,dest):
            if dest==self.target:
                raise OSError("publication interrupted after prepare")
            rename(src,dest)
        with patch.object(local_project,"_rename_new",side_effect=error):
            self.assertEqual(self.receive()["status"],"attention")
        self.assertFalse(self.sent.exists() or self.target.exists())
        self.assertTrue((self.local/"prepared.json").exists())
        stage,=self.box.iterdir()
        inode=stage.stat().st_ino
        file=stage/"src/title.ts"
        original=file.read_bytes()
        file.write_bytes(original[:3])
        self.assertEqual(self.receive()["status"],"attention")
        self.assertEqual(file.read_bytes(),original[:3])
        file.write_bytes(original)
        self.assertEqual(self.receive()["status"],"received")
        self.assertEqual(self.target.stat().st_ino,inode)
        self.unchanged()

    def test_idle_wait_does_not_retake_exclusive_lock_each_second(self):
        with patch.object(review_inbox,"_check",wraps=review_inbox._check) as check:
            self.assertEqual(self.receive(wait=4)["status"],"waiting")
            self.assertLessEqual(check.call_count,2)
        self.assertFalse(any(self.box.iterdir()))
        self.unchanged()


_CUT="""
import os,sys
from pathlib import Path
from stage_e import engineering, local_project
from verification import review_inbox
data,home,originals,box=map(Path,sys.argv[1:5])
goal,point,ref=sys.argv[5:]
rename=local_project._rename_new
def cut(src,dest):
    if dest==box/ref and point=="before":
        os._exit(71)
    rename(src,dest)
    if dest==box/ref and point=="after":
        os._exit(71)
local_project._rename_new=cut
if point=="partial":
    original=os.write
    def partial(fd,value):
        parent=Path(os.readlink("/proc/self/fd/"+str(fd)))
        if parent.is_relative_to(box) and parent.name=="title.ts":
            original(fd,value[:3])
            os.fsync(fd)
            os._exit(71)
        return original(fd,value)
    os.write=partial
review_inbox.receive(data,engineering.Operator(home,"reviewer"),originals,box,goal=goal,wait=0)
"""
