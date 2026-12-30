"""Original ChannelTasks + mobile enrollment, disposable owner partitions. No agent dispatch."""
from base64 import b64encode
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

    @staticmethod
    def packet(raw):
        return dict(name=replay.NAME,size=len(raw),snapshot=sha256(raw).hexdigest(),
                    data=b64encode(raw).decode())

    def select(self,packet):
        idle=self.call()
        self.assertFalse(idle["connected"])
        page=self.call(dict(op="select",stamp=idle["stamp"],copy=packet))
        self.assertNotEqual(page["stamp"],idle["stamp"])
        self.assertEqual(page["mode"],"copy")
        self.assertEqual(page["snapshot"],packet["snapshot"])
        return page,dict(stamp=page["stamp"],copy=packet)

    def test_owner_selected_replay_reconnect_and_restart_without_retaining_file(self):
        old=self.export()
        baseline=self.packet(self.file.read_bytes())
        pinned=self.call()
        self.assertNotIn("stamp",pinned)
        self.call(dict(op="select",stamp="0"*64,copy=baseline),409)
        self.call(self.mark(pinned,"baseline"))
        self.wb.orca_replay_sha256=None
        first,mount=self.select(baseline)
        self.assertNotEqual(first["source"],pinned["source"])
        self.assertIsNone(first["position"])
        self.assertEqual(first["latest"],3)
        saved=self.call(dict(mount,**self.mark(first,"baseline")))
        self.events(23)
        self.export(old)
        added=self.packet(self.file.read_bytes())
        self.wb.orca_replay_sha256=None
        self.assertEqual(self.call(mount),saved)
        self.call(dict(mount,copy=added),409)
        pending,new=self.select(added)
        self.assertEqual(pending["source"],saved["source"])
        self.assertEqual(pending["position"],3)
        self.assertEqual([e["seq"] for e in pending["items"]],list(range(4,24)))
        self.assertEqual(self.call(new),pending)
        self.call(mount,409)
        command=dict(new,**self.mark(pending,"seen"))
        self.assertEqual(self.call(command)["position"],23)
        self.assertEqual(self.call(command)["position"],23)
        receipt=self.host.dialogue._replay_receipt
        self.assertNotIn(added["data"],str(receipt))
        with self.host.deliberations._db(write=False) as db:
            content=str(db.execute("SELECT body FROM orca_replay_bookmarks").fetchall())
            self.assertNotIn(added["data"],content)
            self.assertNotIn("attention_opened",content)
        self.host.dialogue.close()
        self.open()
        self.call(command,409)
        last,active=self.select(added)
        self.assertEqual([e["seq"] for e in last["items"]],[24,25,26])
        history=self.call(dict(active,op="history",snapshot=last["snapshot"],after=3))
        self.assertTrue(history["history"])
        self.assertEqual(self.call(active),last)
        self.assertEqual(self.call(dict(active,**self.mark(last,"seen")))["state"],"current")
        self.wb.orca_replay_sha256=added["snapshot"]
        self.call(active,409)
        self.assertEqual(self.call()["position"],3)

    def test_replacement_release_and_expiry_invalidate_late_confirmations(self):
        self.export()
        packet=self.packet(self.file.read_bytes())
        self.wb.orca_replay_sha256=None
        one,old=self.select(packet)
        late=self.mark(one,"baseline")
        two,new=self.select(packet)
        self.call(dict(old,**late),409)
        self.call(dict(new,**late),409)
        self.call(dict(old,op="select"),409)
        self.call(dict(op="disconnect",stamp=one["stamp"]),409)
        self.assertEqual(self.call(new),two)
        with patch.object(replay,"now",side_effect=[two["expires"]-1,two["expires"]]):
            self.call(dict(new,**self.mark(two,"baseline")),409)
        self.assertEqual(self.call(new),two)
        idle=self.call(dict(op="disconnect",stamp=two["stamp"]))
        self.assertFalse(idle["connected"])
        self.call(dict(new,**self.mark(two,"baseline")),409)
        self.call(new,409)
        three,latest=self.select(packet)
        self.assertEqual(three["state"],"first")
        self.assertEqual(self.call(dict(latest,**self.mark(three,"baseline")))["position"],3)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(latest,403)

    def test_selected_copy_has_closed_bytes_fields_and_does_not_replace_on_failure(self):
        self.export()
        raw=self.file.read_bytes()
        data=json.loads(raw)
        packet=self.packet(raw)
        self.wb.orca_replay_sha256=None
        page,active=self.select(packet)
        invalid=[dict(packet,size=True),dict(packet,snapshot="0"*64),dict(packet,name="other.json"),
                 dict(packet,data="!"+packet["data"][1:]),dict(packet,path=_SECRET),dict(packet,size=replay.LIMIT+1),
                 self.packet(b'{"stream":"x",'+raw[1:]),self.packet(b"[2]"),self.packet(b"{}")]
        for bad in (dict(data,body=_SECRET),dict(data,expires=1),dict(data,expires=8640000000000001),
                    dict(data,latest=True),dict(data,items=[dict(data["items"][0],title=_SECRET),*data["items"][1:]])):
            invalid.append(self.packet(json.dumps(bad).encode()))
        for bad in invalid:
            failure=self.call(dict(active,op="select",copy=bad),409)
            self.assertNotIn(_SECRET,str(failure))
            self.assertEqual(self.call(active),page)
        self.call(dict(active,op="select",**{"through":3}),409)
        self.call(dict(active,op="select",stamp="0"*64),409)
        self.call(dict(active,op="baseline"),409)
        self.assertEqual(self.call(active),page)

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
