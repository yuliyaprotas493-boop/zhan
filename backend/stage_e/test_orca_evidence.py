"""Exercise real manual enrollment. Never dispatch work or manufacture approval receipts."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase

from batch2_protocol import Refusal
from . import dialogue, dialogue_store, orca_evidence as evidence, personal_space

REPO = Path(__file__).resolve().parents[2]


class Evidence(TestCase):
    def setUp(self):
        self.home, self.root, self.out = (Path(self.enterContext(TemporaryDirectory())) for _ in range(3))
        self.host = personal_space.open_space(self.home,create=True)
        self.service = dialogue.Dialogue(self.host)
        self.addCleanup(self.service.close)
        self.wb = self.host.workbench
        self.wb.legacy_source = self.out

    def enroll(self):
        old = sys.path[:]
        try:
            sys.path.insert(0,str(REPO/"backend/orca"))
            import mobile_goal as mobile
            db = self.root/"channel-tasks.json"
            store = mobile.ChannelTasks(db)
            store.create_channel("research","muse.1",instructions="private",members=["bing.1","li_ritual.1"],channel_id="work")
            task = store.create_goal("work",dict(requestId="root-1",authorizationRef="test-user-message",
                originalInput="个人原文",objective="完成研究与交付说明",boundaries="只读文本",acceptance="核对报告",
                expiresAt=time()+3600,maxDispatches=8,retryDelaySec=30,steps=[
                    dict(key="a",seat="bing.1",action="research",instruction="研究 A",effort="min",dependsOn=[]),
                    dict(key="b",seat="li_ritual.1",action="document",instruction="根据 A 写说明",effort="min",dependsOn=["a"])]))
            self.goal = task["id"]
            self.config = self.root/"config.json"
            self.config.write_text(json.dumps(dict(version=1,db=str(db),dataDir=str(self.root),goals=[
                dict(id=self.goal,authorizationDigest=mobile.wake.authorization_digest(db,task),autoReview=False,repairLimit=0)])))
        finally:
            sys.path[:] = old

    def export(self):
        return subprocess.run([sys.executable,"-IB",REPO/"scripts/export_orca_evidence.py",
                               "--isolated-root",self.root,"--goal",self.goal,"--out",self.out],
                              text=True,capture_output=True,timeout=20)

    def test_enrollment_and_reopen(self):
        self.enroll()
        def tree():
            return {p:(p.read_bytes(),p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()}
        before = tree()
        done = self.export()
        self.assertEqual(done.returncode,0,done.stderr)
        self.assertEqual(tree(),before)
        package = self.out/evidence.NAME
        raw = package.read_bytes()
        self.assertEqual(done.stdout.strip(),sha256(raw).hexdigest())
        self.wb.orca_evidence_sha256 = done.stdout.strip()
        result = evidence.handle(self.service,{})
        self.assertEqual(result,self.service.handle("evidence",{}))
        self.assertEqual(result["steps"][1]["depends"],[0])
        self.assertNotIn("review",result["steps"][0])
        self.assertNotIn("个人原文",str(json.loads(raw)))
        self.assertNotIn(str(self.root),str(raw))
        with self.assertRaises(dialogue_store.Conflict):
            evidence.handle(self.service,dict(snapshot=result["snapshot"],file=0))
        self.assertNotEqual(self.export().returncode,0)
        self.assertEqual(raw,package.read_bytes())
        package.write_bytes(raw+b" ")
        with self.assertRaises(dialogue_store.Conflict):
            evidence.handle(self.service,{})

    def test_no_enrollment(self):
        self.enroll()
        data = json.loads(self.config.read_bytes())
        data["goals"][0]["authorizationDigest"] = "0"*64
        self.config.write_text(json.dumps(data))
        self.assertNotEqual(self.export().returncode,0)
        self.assertFalse((self.out/evidence.NAME).exists())

    def test_no_pinned_source_or_permission(self):
        self.assertFalse(evidence.handle(self.service,{})["connected"])
        self.host.personal_space = False
        with self.assertRaises(Refusal):
            evidence.handle(self.service,{})

    def test_invalid_review_and_expiry(self):
        data = dict(schema="orca-evidence/v1",at=1,expires=3,phase="ready",planRevision=1,dispatchCount=0,
                    files=[],steps=[dict(seat="bing.1",action="research",state="ready",repairs=0,revision=1,depends=[])])
        self.assertRaises(ValueError,evidence.project,data,3)
        first = data["steps"][0]
        self.assertRaises(ValueError,evidence.project,data|{"steps":[first|{"depends":[1]},first|{"depends":[0]}]},2)
        data["steps"][0].update(state="accepted",outputDigest="1"*64,review=dict(outputDigest="2"*64))
        self.assertRaises(ValueError,evidence.project,data,2)

    def test_file_content_and_version(self):
        # Byte-level validation only. No goal or approval record generated here.
        raw = "测试文档".encode()
        step = dict(state="accepted",revision=3,outputDigest="1"*64)
        file = dict(kind="md",step=0,revision=3,outputDigest=step["outputDigest"],size=len(raw),
                    base64=b64encode(raw).decode(),sha256=sha256(raw).hexdigest())
        self.assertEqual(evidence.attachment(file,step)["size"],len(raw))
        for content in (b"/home/private/document",b"private key",b"invalid\x00data"):
            bad = file|dict(base64=b64encode(content).decode(),size=len(content),sha256=sha256(content).hexdigest())
            self.assertRaises(ValueError,evidence.attachment,bad,step)
        for changed in (dict(kind="png"),dict(sha256="2"*64),dict(revision=2),dict(outputDigest="4"*64),
                        dict(size=True),dict(base64=file["base64"][:-1])):
            self.assertRaises(ValueError,evidence.attachment,file|changed,step)
