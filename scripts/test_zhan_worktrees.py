"""Run with python -IB scripts/test_zhan_worktrees.py -v in the original checkout.

Synthetic test inputs only. Uses the original local test provider, authorization,
operator-review, patch and worktree code. No production repository or service.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from base64 import b64decode
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
from unittest import TestCase, main
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
QA = Path("/dev/shm/zhan33-qa/orca-parallel")
sys.path[:0] = [str(REPO/"backend"),str(REPO/"backend/orca")]
import mobile_goal as mobile
import engineering_worktree as wt
import goal_web
import goal_engineering
import test_goal_runner as fixture


class ParallelDelivery(TestCase):
    create = fixture.GoalRunnerTests.create
    task = fixture.GoalRunnerTests.task

    def setUp(self):
        QA.mkdir(mode=0o700,exist_ok=True,parents=True)
        self.assertEqual(QA.resolve(),QA)
        self.assertEqual(QA.stat().st_uid,os.getuid())
        self.assertFalse(QA.stat().st_mode & 0o022)
        self.enterContext(patch.dict(os.environ,{
            "PATH":os.environ["PATH"],"HOME":str(QA),"TMPDIR":str(QA),
            "CONSOLE_CORE_BIN":str(REPO/"backend/core-rust/target/release/console-core"),
            "GIT_CONFIG_GLOBAL":os.devnull,"GIT_CONFIG_NOSYSTEM":"1","GIT_TERMINAL_PROMPT":"0",
            "GIT_ALLOW_PROTOCOL":"","GIT_NO_LAZY_FETCH":"1"},clear=True))
        self.enterContext(patch.object(tempfile,"tempdir",str(QA)))
        fixture.GoalRunnerTests.setUp(self)
        self.assertEqual(self.root.parent,QA)
        self.repo = self.root/"repo"
        self.repo.mkdir()
        wt._run(self.repo,"init","-q","--template=")
        for key in "ab":
            (self.repo/(key+".txt")).write_text("old\n")
        wt._run(self.repo,"add","a.txt","b.txt")
        wt._run(self.repo,"-c","user.name=Offline test","-c","user.email=test@example.invalid","commit","-qm","test")
        self.base = wt._run(self.repo,"rev-parse","HEAD").decode().strip()
        self.contract["steps"][1]["dependsOn"] = []
        root = self.create()
        policy = dict(planDigest=root["goalContract"]["digest"],baseCommit=self.base,repo=str(self.repo),
                      deliveries=[dict(taskId=self.ids[key],destination=str(self.root/("delivery-"+key)),
                                       allowedPaths=[key+".txt"]) for key in "ab"])
        self.grant = mobile.wake.authorization_digest(self.db,root)
        self.config = self.root/"config.json"
        self.config.write_text(json.dumps(dict(version=1,db=str(self.db),dataDir=str(self.root),goals=[
            dict(id=self.id,authorizationDigest=self.grant,autoReview=False,repairLimit=0,engineering=policy)])))

    def prepare(self):
        outputs = {key:json.dumps(dict(baseCommit=self.base,changes=[dict(path=key+".txt",
            beforeSha256=sha256(b"old\n").hexdigest(),content=key+"\n")])) for key in "ab"}
        keys = {s["instruction"]:s["key"] for s in self.contract["steps"]}
        def factory(source,cwd):
            client = fixture.GoalRunnerTests.factory(self,source,cwd)
            original = client.call
            def call(method,params,timeout):
                reply = original(method,params,timeout)
                if method == "session/prompt":
                    prompt = json.loads(params["prompt"][0]["text"])
                    client.text_parts = [outputs[keys[prompt["instruction"]]]]
                return reply
            client.call = call
            return client
        for _ in range(2):
            mobile.runner.tick(self.db,self.root,self.id,factory=factory,limit=1)
        for key in "ab":
            task = self.task(key)
            actual = wt.tt.read_output(self.root,task,mobile.ChannelTasks(self.db))
            self.assertEqual(actual,outputs[key])
            wt.tt.review_task(self.db,self.root,task["id"],reviewer="menxia.1",
                output_digest=sha256(actual.encode()).hexdigest(),approved=True,expected_revision=task["revision"],
                evidence="Automated local fixture checked exact base, target and bytes for test "+key)
        mobile.runner.tick(self.db,self.root,self.id,factory=factory,limit=2)
        self.assertEqual(mobile.runner.status(self.db,self.id)["phase"],"waiting_user_acceptance")
        config = mobile.wake.read_config(self.config)
        result = goal_engineering.advance(config,config["goals"][0],self.config,
            mobile.wake.read_config,mobile.wake.authorization_digest)
        self.assertEqual([a["state"] for a in result["actions"]],["delivery_recorded"]*2)
        self.deliveries = {k:self.task(k)["engineeringDelivery"]["deliveryId"] for k in "ab"}
        self.assertNotEqual(*self.deliveries.values())
        artifact = self.root/"goal-artifacts"
        artifact.mkdir(mode=0o700)
        note = artifact/"result.md"
        note.write_bytes("测试补丁 A 的说明".encode())
        note.chmod(0o600)
        config["goals"][0]["attachments"] = {note.name:dict(step="a",path=str(note),
            sha256=sha256(note.read_bytes()).hexdigest(),outputDigest=self.task("a")["textExecution"]["outputDigest"])}
        self.config.write_text(json.dumps(config))

    def verify_export(self):
        # Run the isolated exporter without a Git executable. Verify source immutability.
        from stage_e import orca_evidence
        out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        def inventory():
            return {p:(p.stat().st_mtime_ns,sha256(p.read_bytes()).digest()) for p in self.root.rglob("*") if p.is_file()}
        before = inventory()
        raw = subprocess.check_output([sys.executable,"-IB",REPO/"scripts/export_orca_evidence.py",
            "--isolated-root",self.root,"--goal",self.id,"--out",out],cwd=self.root,
            env={**os.environ,"PATH":str(out)},text=True,timeout=120)
        self.assertEqual(inventory(),before)
        packet = orca_evidence.read_snapshot(out,orca_evidence.NAME,sha256=raw.strip())
        view = orca_evidence.project(packet,orca_evidence.now())
        self.assertEqual(view["phase"],"user_accepted")
        self.assertEqual([s["delivery"]["phase"] for s in view["steps"]],["candidate","changed"])
        self.assertEqual({s["delivery"]["deliveryId"] for s in view["steps"]},set(self.deliveries.values()))
        self.assertNotIn(str(self.root),str(packet))
        self.assertEqual(b64decode(orca_evidence.project(packet,orca_evidence.now(),0)["base64"]),"测试补丁 A 的说明".encode())
        packet["steps"][0]["delivery"]["revision"] += 1
        with self.assertRaises(ValueError):
            orca_evidence.project(packet,orca_evidence.now())

    def dispatch(self,key,operation):
        return goal_web.dispatch(self.config,None,dict(action="worktree",id=self.id,
            delivery=self.deliveries[key],operation=operation))

    def restart(self,key,operation):
        raw = subprocess.check_output([sys.executable,"-IB",wt.__file__,self.config,self.id,
            self.deliveries[key],operation],cwd=self.root,timeout=90)
        return json.loads(raw)

    def test_two_workers_and_restart(self):
        self.prepare()
        both = Barrier(2,timeout=90)
        def worker(key):
            record = self.dispatch(key,"create")
            self.assertTrue(record["candidateIntact"])
            tree = Path(record["path"])
            both.wait()
            other = "b" if key=="a" else "a"
            self.assertEqual((tree/(key+".txt")).read_text(),key+"\n")
            self.assertEqual((tree/(other+".txt")).read_text(),"old\n")
            self.assertEqual(wt._worktree_git(tree,self.repo/".git/objects","diff","--cached","--name-only"),
                             (key+".txt\n").encode())
            (tree/"in-progress.txt").write_text(key)
            both.wait()
            self.assertEqual((tree/"in-progress.txt").read_text(),key)
            (tree/"in-progress.txt").unlink()
            return tree
        with ThreadPoolExecutor(max_workers=2) as pool:
            left,right = pool.map(worker,"ab")
        self.assertNotEqual(left,right)
        self.assertTrue(self.restart("a","list")["candidateIntact"])
        self.assertTrue(self.restart("b","list")["candidateIntact"])
        results = mobile.execute(self.config,self.id,self.grant,"results",owner=True)
        self.assertEqual({d["deliveryId"] for d in results["deliveries"]},set(self.deliveries.values()))
        mobile.execute(self.config,self.id,self.grant,"accept "+results["token"]+" isolated-worktree-test",owner=True)
        self.assertEqual(mobile.runner.status(self.db,self.id)["phase"],"user_accepted")
        pending = right/"b.txt"
        pending.write_text("local edit\n")
        self.assertFalse(self.restart("b","list")["canRemove"])
        with self.assertRaisesRegex(ValueError,"changes beyond"):
            self.dispatch("b","remove")
        self.assertEqual(pending.read_text(),"local edit\n")
        self.verify_export()
        original = wt._bare
        def interrupt(cwd,git_dir,objects,*args,**kw):
            if args[:1] == ("update-ref",):
                raise InterruptedError("stop after durable cleanup phase")
            return original(cwd,git_dir,objects,*args,**kw)
        with patch.object(wt,"_bare",side_effect=interrupt):
            with self.assertRaises(InterruptedError):
                self.dispatch("a","remove")
        self.assertEqual(self.restart("a","list")["phase"],"cleanup")
        self.assertTrue(self.restart("a","remove")["removed"])
        self.assertFalse(left.exists())
        self.assertEqual(pending.read_text(),"local edit\n")
        pending.write_text("b\n")
        self.assertTrue(self.restart("b","remove")["removed"])
        self.assertFalse(right.exists())
        self.assertEqual(wt._run(self.repo,"rev-parse","HEAD").decode().strip(),self.base)
        self.assertEqual(wt._run(self.repo,"status","--porcelain"),b"")
        self.assertEqual(wt._run(self.repo,"remote"),b"")


if __name__ == "__main__":
    main()
