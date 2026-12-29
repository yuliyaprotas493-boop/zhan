"""Exercise the private SQLite partition and real transport route without inference."""
from base64 import b64encode, b64decode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from . import dialogue, dialogue_store, personal_space, room_transfers
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX


def uid():
    return str(uuid4())


def payload(content=b"line A\r\nline B\n",name="售后.md"):
    return dict(name=name,size=len(content),sha256=sha256(content).hexdigest(),bytes=b64encode(content).decode())


class Transfers(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.open(True)
        self.a,self.b,self.c = (bot_id(n) for n in ("muse","hubu","xingbu"))
        self.room = uid()
        self.start = dict(op="send",requestId=uid(),session=self.host.dialogue.revision,
                          kind="direct",title="",people=[self.a],to=[self.a],revision=0,file=payload())

    def open(self, create=False):
        self.host = personal_space.open_space(self.home,create=create)
        scope = dialogue.opened(self.host)
        scope.__enter__()
        self.addCleanup(scope.__exit__,None,None,None)

    def call(self, body, want=200):
        status,data,kind = dispatch(self.host,PREFIX+"/dialogue/transfers",dict({"room":self.room},**body))
        self.assertEqual((status,kind),(want,"json"),data.get("error"))
        if status==200:
            self.assertIs(data["actionAllowed"],False)
            self.assertEqual(data["version"],1)
        return data

    def test_direct_restart_delivery_verify_and_no_prompt(self):
        self.assertFalse(self.call(dict(op="list"))["rows"])
        data = self.call(self.start)
        record = data["receipt"]
        self.assertEqual(record["recipients"][0]["actor"],self.a)
        self.assertIsNone(record["recipients"][0]["verified"])
        self.assertNotIn("bytes",str(record))
        view = self.host.dialogue.handle("view/"+self.room,None)
        self.assertEqual(view["usage"]["used"],0)
        self.assertTrue(view["turns"][0]["transfer"])
        self.assertFalse(view["turns"][0]["replies"])
        self.assertNotIn("售后",str(view))
        self.assertNotIn("line A",str(view))
        with self.host.deliberations._db() as db:
            self.assertNotIn("transfer",dialogue_store.turns(db,self.room,include_marks=False)[0])
            self.assertFalse(db.execute("SELECT 1 FROM dialogue_work").fetchone())
        self.host.dialogue.close()
        self.open()
        self.assertEqual(self.call(self.start)["receipt"],record)
        self.assertEqual(self.call(dict(op="resolve",id=record["id"]))["receipt"],record)
        self.assertEqual(self.call(dict(op="list",focus=record["id"]))["focus"],record)
        fetch = dict(op="fetch",id=record["id"],actor=self.a,sha256=record["sha256"])
        self.call(dict(fetch,actor=self.b),409)
        data = self.call(fetch)
        self.assertEqual(data["bytes"],self.start["file"]["bytes"])
        self.assertIsNone(data["receipt"]["recipients"][0]["verified"])
        confirm = dict(fetch,op="confirm",proof=data["proof"])
        self.call(dict(confirm,proof=uid()),409)
        saved = self.call(confirm)["receipt"]
        self.assertIsInstance(saved["recipients"][0]["verified"],int)
        self.assertEqual(self.call(confirm)["receipt"],saved)
        self.assertEqual(self.call(dict(op="list"))["rows"],[saved])

    def test_distinct_group_mailboxes_and_owner_forward(self):
        group = dict(self.start,people=[self.a,self.b,self.c],title="协作",kind="group",to=[self.b,self.a])
        record = self.call(group)["receipt"]
        take = dict(op="fetch",id=record["id"],sha256=record["sha256"],actor=self.a)
        self.call(dict(take,actor=self.c),409)
        self.call(dict(take,room=uid()),409)
        found = self.call(take)
        self.call(dict(take,op="confirm",actor=self.b,proof=found["proof"]),409)
        confirmed = self.call(dict(take,op="confirm",proof=found["proof"]))["receipt"]
        self.assertTrue(confirmed["recipients"][1]["verified"])
        self.assertIsNone(confirmed["recipients"][0]["verified"])
        source = dict(id=record["id"],sha256=record["sha256"],actor=self.a)
        forward = dict(group,source=source,to=[self.c],requestId=uid(),revision=1)
        del forward["file"]
        self.call(dict(forward,source=dict(source,actor=self.c),to=[self.b]),409)
        self.call(dict(forward,to=[self.a]),409)
        fwd = self.call(forward)["receipt"]
        self.assertEqual(fwd["source"]["actor"],self.a)
        self.assertEqual(self.call(dict(take,id=fwd["id"],actor=self.c))["bytes"],group["file"]["bytes"])
        self.call(dict(take,id=fwd["id"]),409)
        self.assertEqual(len(self.call(dict(op="list"))["rows"]),2)
        self.assertEqual(self.call(dict(op="list",before=2))["rows"][0]["turn"],1)

    def test_wrong_scope_revocation_and_inactive_recipients(self):
        record = self.call(self.start)["receipt"]
        fetch = dict(op="fetch",id=record["id"],sha256=record["sha256"],actor=self.a)
        profiles = self.host.dialogue.profiles()
        profiles[self.a]["status"]="paused"
        with patch.object(self.host.dialogue,"profiles",return_value=profiles):
            self.call(fetch,409)
            self.call(dict(self.start,revision=1,requestId=uid()),409)
        with patch.object(self.host,"personal_space",False):
            self.call(fetch,403)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        self.call(fetch,403)
        self.call(dict(op="list"),403)
        with TemporaryDirectory() as other:
            self.home = Path(other)
            self.open(True)
            self.assertFalse(self.call(dict(op="list"))["rows"])
            self.call(self.start,409)
            self.call(fetch,409)

    def test_unknown_delivery_cancel_replay_and_competing_requests(self):
        self.assertIsNone(self.call(dict(op="resolve",id=self.start["requestId"]))["receipt"])
        self.call(self.start,409)
        send = dict(self.start,requestId=uid())
        with ThreadPoolExecutor(2) as pool:
            x,y = list(pool.map(self.call,[send,send]))
        self.assertEqual(x,y)
        self.call(dict(send,file=payload(b"different")),409)
        self.call(dict(send,requestId=uid()),409)
        self.assertEqual(len(self.call(dict(op="list"))["rows"]),1)
        self.host.dialogue.handle("organize",dict(room=self.room,revision=1,labelVersion=0,
                                                archived=True,pinned=False,alias=""))
        self.call(dict(send,requestId=uid(),revision=1),409)
        receipt = x["receipt"]
        self.call(dict(op="fetch",id=receipt["id"],sha256=receipt["sha256"],actor=self.a),409)

    def test_rollback_corruption_and_quota(self):
        with patch.object(room_transfers,"_receipt",side_effect=dialogue_store.Conflict("中断")):
            self.call(self.start,409)
        self.assertEqual(self.host.dialogue.handle("",None)["rooms"],[])
        self.assertFalse(self.call(dict(op="list"))["rows"])
        with patch.object(room_transfers,"_SPACE",1):
            self.call(self.start,409)
        item = self.call(self.start)["receipt"]
        with self.host.deliberations._db(write=True) as db:
            db.execute("UPDATE room_files SET content=?",(b"x"*item["size"],))
        self.call(dict(op="fetch",id=item["id"],sha256=item["sha256"],actor=self.a),409)

    def test_binary_roundtrip_and_input_validation(self):
        cases = [payload(b"", "empty.txt"),payload(name="a/b.txt"),payload(name="..\\b.txt"),
                 payload(name=".env.txt"),payload(name="凭据.txt"),payload(name="x.exe"),payload(name="text.jpg"),
                 payload(b"\0"),payload(b"\xff"),payload(b"a"*4097),payload(b"\n"*2000),
                 payload(b"password=example"),payload(b"x"*(256*1024+1)),payload(b"x"*(512*1024+1),"large.pdf"),
                 dict(payload(),sha256="0"*64),dict(payload(),size=True),dict(payload(),path="a"),
                 dict(payload(),bytes="!"*len(payload()["bytes"]))]
        for file in cases:
            self.call(dict(self.start,file=file),409)
        for changes in [dict(to=[]),dict(to=[self.b]),dict(to=[self.a,self.a]),dict(fromActor=self.a),
                        dict(revision=True),dict(path="/tmp"),dict(session=uid())]:
            self.call(dict(self.start,**changes),409)
        self.assertFalse(self.call(dict(op="list"))["rows"])
        raw = b"%PDF-" + bytes(range(256))*1000
        record = self.call(dict(self.start,file=payload(raw,"报告.pdf")))["receipt"]
        found = self.call(dict(op="fetch",id=record["id"],actor=self.a,sha256=record["sha256"]))
        self.assertEqual(b64decode(found["bytes"]),raw)

    def test_regular_note_is_not_a_transfer_and_prompt_excludes_history(self):
        self.call(self.start)
        duplicate = dict(self.start,room=self.room,revision=1,requestId=uid(),mode="note",
                         to=None,quote=None,text="同区文件已存入本话题的收件箱。")
        for field in ("op","file","session"):
            del duplicate[field]
        data = self.host.dialogue.handle("",duplicate)
        self.assertTrue(data["turns"][0]["transfer"])
        self.assertNotIn("transfer",data["turns"][1])
        with self.host.deliberations._db() as db:
            item = dialogue._context(db,self.room,duplicate["requestId"],2,{"id":self.a})
            self.assertEqual(item["history"],[])

    def test_revocation_during_delivery_rolls_back_entire_room(self):
        profiles = self.host.dialogue.profiles()
        changed = dict(profiles)
        changed[self.a]=dict(profiles[self.a],status="paused")
        with patch.object(self.host.dialogue,"profiles",side_effect=[profiles,changed]):
            self.call(self.start,409)
        self.assertFalse(self.host.dialogue.handle("",None)["rooms"])
        self.assertFalse(self.call(dict(op="list"))["rows"])
