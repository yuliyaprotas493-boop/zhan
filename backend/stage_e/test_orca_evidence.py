"""Exercise real manual enrollment. Never dispatch work or manufacture approval receipts."""
from base64 import b64decode, b64encode
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, dialogue_store, orca_evidence as evidence, personal_space

REPO = Path(__file__).resolve().parents[2]


def upload(blob):
    return dict(op="inspect",name=evidence.NAME,snapshot=sha256(blob).hexdigest(),
                size=len(blob),data=b64encode(blob).decode())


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
        body = dict(snapshot=result["snapshot"],source=result["source"],file=0,offset=0,sha256="f"*64)
        with self.assertRaises(dialogue_store.Conflict):
            evidence.handle(self.service,body)
        other = Path(self.enterContext(TemporaryDirectory()))
        (other/evidence.NAME).write_bytes(raw)
        self.wb.legacy_source = other
        self.assertNotEqual(evidence.handle(self.service,{})["source"],result["source"])
        with patch.object(evidence,"read_snapshot",side_effect=AssertionError("stale request opened new directory")):
            with self.assertRaises(dialogue_store.Conflict):
                evidence.handle(self.service,body)
        self.wb.legacy_source = self.out
        def switch(*args,**kwargs):
            self.wb.legacy_source = other
            return json.loads(raw)
        with patch.object(evidence,"read_snapshot",side_effect=switch):
            with self.assertRaises(dialogue_store.Conflict):
                evidence.handle(self.service,{})
        self.wb.legacy_source = self.out
        with patch.object(self.service,"check",side_effect=[self.host.deliberations,Refusal("DISCUSSION_GRANT_REVOKED")]):
            with self.assertRaises(Refusal):
                evidence.handle(self.service,{})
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

    def test_selected_copy_is_not_a_mount_or_an_approval(self):
        self.enroll()
        done = self.export()
        self.assertEqual(done.returncode,0,done.stderr)
        package = self.out/evidence.NAME
        raw = package.read_bytes()
        body = upload(raw)
        self.assertEqual(body["snapshot"],done.stdout.strip())
        self.wb.legacy_source = None
        before = {p:p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        result = evidence.handle(self.service,body)
        self.assertEqual(result["mode"],"copy")
        self.assertEqual(result["snapshot"],done.stdout.strip())
        self.assertFalse(result["actionAllowed"])
        self.assertEqual(result["steps"][1]["depends"],[0])
        self.assertNotIn("review",result["steps"][0])
        self.assertNotIn("data",result)
        self.assertFalse(evidence.handle(self.service,{})["connected"])
        self.assertIsNone(self.wb.legacy_source)
        self.assertEqual(before,{p:p.read_bytes() for p in self.home.rglob("*") if p.is_file()})

        file = dict(body,source=result["source"],file=0,sha256="f"*64)
        data = json.loads(raw)
        for invalid in (dict(body,name="../"+evidence.NAME),dict(body,snapshot="1"*64),
                        dict(body,size=True),dict(body,size=evidence.LIMIT+1),dict(body,data="!"*len(body["data"])),
                        dict(body,extra="x"),file,dict(file,file=True),dict(file,source="0"*64),
                        upload(raw.replace(b'{"schema"',b'{"schema":"duplicate","schema"')),
                        upload(json.dumps(dict(data,expires=1)).encode()),
                        upload(json.dumps(dict(data,private="private-fixture")).encode()),
                        upload(json.dumps(dict(data,files=[{"step":0}])).encode())):
            with self.assertRaises(dialogue_store.Conflict) as err:
                evidence.handle(self.service,invalid)
            self.assertNotIn("private-fixture",str(err.exception))
        self.assertEqual(package.read_bytes(),raw)

        self.wb.legacy_source = self.out
        self.wb.orca_evidence_sha256 = body["snapshot"]
        with self.assertRaises(dialogue_store.Conflict):
            evidence.handle(self.service,body)
        original = evidence.handle(self.service,{})
        self.assertNotIn("mode",original)
        self.assertNotEqual(original["source"],result["source"])
        self.assertEqual(original["steps"],result["steps"])
        self.wb.orca_evidence_sha256 = None
        with patch.object(self.service,"check",side_effect=[self.host.deliberations,Refusal("DISCUSSION_GRANT_REVOKED")]):
            with self.assertRaises(Refusal):
                evidence.handle(self.service,body)
        with patch.object(self.host,"personal_space",False), self.assertRaises(Refusal):
            evidence.handle(self.service,body)
        self.service.close()
        with self.assertRaises(Refusal):
            evidence.handle(self.service,body)

    def test_regrant_during_read_invalidates_both_sources(self):
        self.enroll()
        done = self.export()
        self.assertEqual(done.returncode,0,done.stderr)
        manual = upload((self.out/evidence.NAME).read_bytes())
        project = evidence.project
        def interrupt(*args,**kwargs):
            result = project(*args,**kwargs)
            old = self.wb.session
            stop = self.host.root.parent/"DELIBERATIONS_REVOKED"
            stop.touch(exist_ok=False)
            with self.assertRaises(Refusal):
                self.service.check()
            stop.unlink()
            self.assertIs(self.service.check(),self.host.deliberations)
            self.assertNotEqual(old,self.wb.session)
            return result
        for body in (manual,{}):
            self.wb.orca_evidence_sha256 = None if body else manual["snapshot"]
            first = evidence.handle(self.service,body)
            with patch.object(evidence,"project",side_effect=interrupt), self.assertRaises(dialogue_store.Conflict):
                evidence.handle(self.service,body)
            after = evidence.handle(self.service,body)
            self.assertNotEqual(first["source"],after["source"])
            self.assertEqual(first["snapshot"],after["snapshot"])
            stale = dict(body,snapshot=first["snapshot"],file=0,sha256="f"*64,source=first["source"])
            if not body:
                stale["offset"]=0
            with patch.object(evidence,"project",side_effect=AssertionError("stale request parsed a new copy")), \
                    self.assertRaises(dialogue_store.Conflict):
                evidence.handle(self.service,stale)

    def test_request_limit_is_scoped_to_personal_inspection(self):
        from email.message import Message
        from io import BytesIO
        from types import SimpleNamespace
        from orca import stage_e_mount as bridge
        self.host.dialogue = self.service
        self.enroll()
        self.assertEqual(self.export().returncode,0)
        original = (self.out/evidence.NAME).read_bytes()
        # Whitespace padding exercises the request limit only, without adding a review.
        large = json.dumps(upload(original.ljust(800000,b" "))).encode()
        self.assertGreater(len(large),1_000_000)
        path = bridge.routes.PREFIX+"/dialogue/evidence"
        def submit(payload,route=path,*,personal=True,origin=True,claimed=None,session=None):
            server = SimpleNamespace(stage_e=self.wb,desktop_turn=SimpleNamespace(personal=personal),
                                     auth=b"Bearer isolated-test")
            headers = Message()
            headers["Content-Type"]="application/json"
            headers["Content-Length"]=str(claimed if claimed is not None else len(payload))
            headers["Host"]="127.0.0.1"
            headers["Authorization"]=server.auth.decode()
            headers["X-Zhan-Discussion-View"]=session or self.wb.session
            if origin:
                headers["Origin"]="http://127.0.0.1"
            replies=[]
            handler = SimpleNamespace(server=server,headers=headers,path=route,rfile=BytesIO(payload),
                                      reply=lambda code,_,mime:replies.append(code))
            self.assertTrue(bridge.handle_post(handler))
            return replies,handler.rfile.tell()
        self.assertEqual(submit(large),([200],len(large)))
        self.assertEqual(submit(large,origin=False),([403],0))
        self.assertEqual(submit(large,personal=False),([400],0))
        self.assertEqual(submit(large,path+"?q"),([400],0))
        self.assertEqual(submit(large,bridge.routes.PREFIX+"/dialogue/replay"),([400],0))
        self.assertEqual(submit(large,claimed=evidence.REQUEST_LIMIT+1),([400],0))
        self.assertEqual(submit(b"{}".ljust(1_000_001,b" ")),([400],1_000_001))
        self.assertEqual(submit(large,session="stale")[0],[403])
        self.assertEqual(submit(b"{}")[0],[200])
        def changed(*args):
            self.wb.session="new-view"
            return 200,{},"json"
        with patch.object(bridge.routes,"post",side_effect=changed):
            self.assertEqual(submit(b"{}")[0],[403])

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
        for items in ([],{},[{}]*5):
            self.assertRaises(ValueError,evidence.project,data|{"steps":[first|{"returns":items}]},2)
        self.assertRaises(ValueError,evidence.project,data|{"steps":[first|{"depends":[1]},first|{"depends":[0]}]},2)
        data["steps"][0].update(state="accepted",outputDigest="1"*64,review=dict(outputDigest="2"*64))
        self.assertRaises(ValueError,evidence.project,data,2)

    def test_return_privacy(self):
        self.assertTrue(evidence.visible_reason("缺少第二项的核验依据。"))
        for reason in ("",False," a","a"*601,"部分说明\n后文","原件 /tmp/source","password",
                       "会话标识", "私钥","邮寄 a@example.invalid","数字 12345678","a\u202eb"):
            self.assertFalse(evidence.visible_reason(reason))

    def test_aligned_parts(self):
        # Isolated bytes exercise the transport, without creating a reviewed step.
        boundary = evidence.CHUNK*evidence.BATCH
        raw = b"x"*(boundary-1)+"中".encode()
        digest = sha256(raw).hexdigest()
        file = dict(size=len(raw),sha256=digest,base64=b64encode(raw).decode())
        first = evidence._parts(file,0,digest)
        self.assertNotIn("base64",first)
        self.assertEqual(len(first["parts"]),evidence.BATCH)
        self.assertEqual(first["parts"][-1]["next"],boundary)
        tail = evidence._parts(file,boundary,digest)
        self.assertIsNone(tail["parts"][0]["next"])
        result = bytearray()
        for part in first["parts"]+tail["parts"]:
            self.assertEqual(part["offset"],len(result))
            blob = b64decode(part["base64"],validate=True)
            self.assertEqual(sha256(blob).hexdigest(),part["sha256"])
            result.extend(blob)
        self.assertEqual(raw,result)
        for offset in (True,-1,1,len(raw),boundary+evidence.CHUNK):
            self.assertRaises(ValueError,evidence._parts,file,offset,digest)
        self.assertRaises(ValueError,evidence._parts,file,0,"0"*64)

    def test_file_content_and_version(self):
        # Byte-level validation only. No goal or approval record generated here.
        raw = "测试文档".encode()
        step = dict(state="accepted",revision=3,outputDigest="1"*64)
        file = dict(kind="md",step=0,revision=3,outputDigest=step["outputDigest"],size=len(raw),
                    base64=b64encode(raw).decode(),sha256=sha256(raw).hexdigest())
        self.assertEqual(evidence.attachment(file,step)["size"],len(raw))
        scanned = ((file["kind"],file["sha256"]),)
        self.assertEqual(evidence.attachment(file,step,scanned=scanned),evidence.attachment(file,step))
        for content in (str(self.home/"document").encode(),b"private key",b"invalid\x00data"):
            bad = file|dict(base64=b64encode(content).decode(),size=len(content),sha256=sha256(content).hexdigest())
            self.assertRaises(ValueError,evidence.attachment,bad,step)
            self.assertRaises(ValueError,evidence.attachment,bad,step,scanned=scanned)
            self.assertRaises(ValueError,evidence.attachment,bad|{"sha256":file["sha256"]},step,scanned=scanned)
        for changed in (dict(kind="png"),dict(sha256="2"*64),dict(revision=2),dict(outputDigest="4"*64),
                        dict(size=True),dict(base64=file["base64"][:-1])):
            self.assertRaises(ValueError,evidence.attachment,file|changed,step)
