"""Original ChannelTasks + mobile enrollment, disposable owner partitions. No agent dispatch."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from . import dialogue, orca_replay as replay, personal_space
from .project_routes import dispatch
from .routes import PREFIX

REPO=Path(__file__).resolve().parents[2]
_SCRIPT=REPO/"scripts"/"export_orca_replay.py"
_SECRET="PRIVATE_BODY_DO_NOT_EXPORT"


class Replay(TestCase):
    def folder(self):
        return Path(self.enterContext(TemporaryDirectory()))

    def setUp(self):
        self.home,self.root,self.out=self.folder(),self.folder(),self.folder()
        self.open(True)
        with patch.object(sys,"path",[str(REPO/"backend/orca"),*sys.path]):
            import mobile_goal
        self.mobile=mobile_goal
        self.db=self.root/"channel-tasks.json"
        self.store=mobile_goal.ChannelTasks(self.db)
        self.store.create_channel("research","muse.1",instructions=_SECRET,
                                  members=["bing.1","li_ritual.1"],channel_id="room")
        self.goal=self.enroll()
        self.step=self.store.get_task(self.goal)["goalContract"]["stepIds"]["a"]
        self.file=self.out/replay.NAME

    def open(self,create=False):
        self.host=personal_space.open_space(self.home,create=create)
        self.enterContext(dialogue.opened(self.host))
        self.wb=self.host.workbench
        self.wb.legacy_source=self.out

    def enroll(self):
        contract=dict(requestId="root-"+str(uuid4())[:8],authorizationRef="isolated-confirmation",
                      originalInput=_SECRET,objective="研究方案",boundaries="只读研讨",acceptance="核对提案",
                      expiresAt=time()+3600,maxDispatches=8,retryDelaySec=30,steps=[
                          dict(key="a",seat="bing.1",action="research",instruction="研究",effort="min",dependsOn=[]),
                          dict(key="b",seat="li_ritual.1",action="document",instruction="写说明",effort="min",dependsOn=["a"])])
        task=self.store.create_goal("room",contract)
        path=self.root/"config.json"
        config=json.loads(path.read_bytes()) if path.exists() else dict(version=1,db=str(self.db),dataDir=str(self.root),goals=[])
        config["goals"].append(dict(id=task["id"],authorizationDigest=self.mobile.wake.authorization_digest(self.db,task),
                                    autoReview=False,repairLimit=0))
        path.write_text(json.dumps(config))
        return task["id"]

    def export(self,old=None,*,goal=None,out=None,fail=False):
        out=out or self.out
        args=[sys.executable,"-IB",_SCRIPT,"--isolated-root",self.root,"--goal",goal or self.goal,"--out",out]
        if old is not None:
            args+=["--replace-sha256",old]
        p=subprocess.run(args,capture_output=True,text=True,timeout=30)
        if fail:
            self.assertNotEqual(p.returncode,0)
            self.assertNotIn(str(self.root),p.stderr)
            return
        self.assertEqual(p.returncode,0,p.stderr)
        data=(out/replay.NAME).read_bytes()
        self.assertEqual(p.stdout.strip(),sha256(data).hexdigest())
        for secret in (_SECRET,str(self.root),self.goal,self.step,"authorizationDigest","instruction","token"):
            self.assertNotIn(secret,data.decode())
        self.wb.legacy_source=out
        self.wb.orca_replay_sha256=p.stdout.strip()
        return p.stdout.strip()

    def call(self,body=None,want=200):
        status,data,kind=dispatch(self.host,PREFIX+"/dialogue/replay",body if body is not None else {})
        self.assertEqual((status,kind),(want,"json"),data.get("error"))
        if want==200:
            self.assertIs(data["actionAllowed"],False)
            self.assertNotIn(_SECRET,str(data))
        return data

    @staticmethod
    def mark(page,op,through=None):
        return dict(op=op,snapshot=page["snapshot"],proof=page["proof"],
                    through=page["through"] if through is None else through)

    def events(self,count):
        for n in range(count):
            self.store.add_attention_python("reply",_SECRET+str(n),task_id=self.step,body=_SECRET)

    def test_first_seen_and_confirmed_reconnect_private_projection(self):
        self.assertFalse(self.call()["connected"])
        q=self.store.add_attention_python("question",_SECRET,task_id=self.step,body=_SECRET)
        self.store.answer_question(q["id"],_SECRET)
        other=self.enroll()
        self.store.add_attention_python("reply",_SECRET,task_id=other)
        def files():
            return {f.name:(f.stat().st_mtime_ns,f.read_bytes()) for f in self.root.iterdir() if f.is_file()}
        before=files()
        pin=self.export()
        self.assertEqual(before,files())
        page=self.call()
        self.assertEqual((page["state"],page["position"],page["items"]),("first",None,[]))
        history=self.call(dict(op="history",snapshot=pin,after=page["floor"]))
        self.assertNotIn("proof",history)
        original=self.store.mobile_events_since(self.goal,0)["items"]
        self.assertEqual([i["kind"] for i in original],[i["kind"] for i in history["items"]])
        self.assertNotIn(q["id"],str(history))
        self.assertEqual(self.call(),page)
        start=self.call(self.mark(page,"start",page["floor"]))
        self.assertEqual(start["items"],history["items"])
        self.call(self.mark(start,"seen",start["latest"]+1),409)
        command=self.mark(start,"seen",2)
        saved=self.call(command)
        self.assertEqual(self.call(command),saved)
        self.call(self.mark(start,"seen",3),409)
        self.host.dialogue.close()
        self.open()
        self.wb.orca_replay_sha256=pin
        self.assertEqual(self.call(),saved)
        self.assertEqual(saved["items"][0]["seq"],3)
        self.assertEqual(self.call(self.mark(saved,"seen"))["state"],"current")

    def test_101_changes_across_original_and_mobile_pages_then_gap(self):
        old=self.export()
        previous=self.call(self.mark(self.call(),"baseline"))
        self.events(101)
        self.assertTrue(self.store.mobile_events_since(self.goal,previous["position"])["more"])
        pin=self.export(old)
        page=self.call()
        seen=[]
        while page["more"] or page["items"]:
            seen.extend(e["seq"] for e in page["items"])
            self.assertEqual(self.call(),page)
            page=self.call(self.mark(page,"seen"))
        self.assertEqual(seen,list(range(previous["latest"]+1,previous["latest"]+102)))
        self.events(201)
        self.assertTrue(self.store.mobile_events_since(self.goal,page["position"])["resetRequired"])
        self.export(pin)
        gap=self.call()
        self.assertEqual(gap["state"],"gap")
        self.assertTrue(gap["resetRequired"])
        self.assertEqual(gap["position"],page["position"])
        self.assertEqual(gap["latest"]-gap["floor"],200)
        self.call(self.mark(gap,"seen"),409)
        resumed=self.call(self.mark(gap,"start",gap["floor"]))
        self.assertEqual(resumed["items"][0]["seq"],gap["floor"]+1)

    def test_sources_and_stale_snapshots_do_not_share_positions(self):
        pin=self.export()
        old=self.file.read_bytes()
        current=self.call(self.mark(self.call(),"baseline"))
        other=self.enroll()
        second=self.folder()
        self.export(out=second,goal=other)
        page=self.call()
        self.assertTrue(page["switched"])
        self.assertNotEqual(page["source"],current["source"])
        self.assertIsNone(page["position"])
        self.call(self.mark(page,"start",0))
        self.wb.legacy_source=self.out
        self.wb.orca_replay_sha256=pin
        self.assertEqual(self.call()["position"],current["position"])
        self.events(1)
        self.export(pin)
        self.call(self.mark(self.call(),"seen"))
        newer=self.file.read_bytes()
        self.file.write_bytes(old)
        self.wb.orca_replay_sha256=pin
        self.assertEqual(self.call()["state"],"older")
        data=json.loads(newer)
        data["items"][0]["at"]-=1000
        self.file.write_text(json.dumps(data))
        self.wb.orca_replay_sha256=sha256(self.file.read_bytes()).hexdigest()
        blocked=self.call()
        self.assertEqual(blocked["state"],"changed")
        self.assertNotIn("proof",blocked)

    def test_bad_source_stale_request_and_closed_shape(self):
        pin=self.export()
        original=self.file.read_bytes()
        self.export(fail=True)
        self.export("0"*64,fail=True)
        self.assertEqual(self.file.read_bytes(),original)
        self.assertEqual(self.wb.orca_replay_sha256,pin)
        page=self.call()
        bad=self.mark(page,"baseline")
        for arg in [dict(op="restart"),dict(through=True),dict(proof="0"*64),dict(extra=1)]:
            self.call({**bad,**arg},409)
        for change in ("gap","secret","expired","pin"):
            value=json.loads(original)
            if change=="gap":
                value["items"][1]["seq"]+=1
            elif change=="secret":
                value["items"][1]["title"]=_SECRET
            elif change=="expired":
                value["expires"]=1
            self.file.write_bytes(json.dumps(value).encode())
            self.wb.orca_replay_sha256=pin if change=="pin" else sha256(self.file.read_bytes()).hexdigest()
            self.call(want=409)
        self.file.write_bytes(original)
        self.assertEqual(self.call()["state"],"first")
        with patch.object(self.host,"personal_space",False):
            self.call(want=403)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(want=403)

    def test_atomic_replay_and_failure_before_commit(self):
        self.export()
        first=self.call()
        start=self.mark(first,"start",0)
        with patch.object(replay,"_save",side_effect=ValueError("interrupted")):
            with self.assertRaises(ValueError):
                replay.handle(self.host.dialogue,start)
        self.assertEqual(self.call(),first)
        page=self.call(start)
        command=self.mark(page,"seen",1)
        with ThreadPoolExecutor(2) as pool:
            outcomes=list(pool.map(self.call,[command,command]))
        self.assertEqual(outcomes[0],outcomes[1])
        self.assertEqual(self.call()["position"],1)
