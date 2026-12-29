"""Exercise the owner partition and actual journal writes, without running a model."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue_activity as activity, dialogue_marks, dialogue_store as store
from .personal_space import open_space
from .roster import bot_id


class Activity(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.host = open_space(self.home, create=True)
        self.member, self.other = bot_id("muse"), bot_id("hubu")
        self.room = str(uuid4())
        self.window = dict(start=1000, end=2000)
        with self.host.deliberations._db(write=True) as db:
            store.setup(db)

    def add(self, db, rev, mode="note", at=1000):
        people = [self.member, self.other]
        key = str(uuid4())
        body = dict(requestId=key, room=self.room, revision=rev, kind="group", title="讨论",
                    mode=mode, people=people, to=self.member if mode == "ask" else None, quote=None,
                    text={"note":"本机笔记原文", "lookup":"本机用量"}.get(mode, "原问题"))
        profiles = {mid:dict(name=name, status="active") for mid, name in zip(people, ["甲", "乙"])}
        body["connection"] = str(uuid4())
        store.append(db, body, profiles, dict(model="测试", remaining=5, revision=body["connection"]), lambda *_: "本机查询")
        db.execute("UPDATE dialogue_turns SET at=? WHERE id=?", (at, key))
        return key

    def read(self, **fields):
        return activity.handle(self.host, {**self.window, **fields})

    def test_usage_by_actual_worker_and_private_note_redaction(self):
        with self.host.deliberations._db(write=True) as db:
            self.add(db, 0, at=999)
            self.add(db, 1)
            self.add(db, 2, "lookup")
            key = self.add(db, 3, "each", 1999)
            result = store.encode(dict(prompt=12, completion=4, elapsedMs=40, text="回复原文", request="不外露"))
            db.execute("UPDATE dialogue_work SET status='answered',result=? WHERE turn=? AND actor=?",
                       (result, key, self.member))
            db.execute("UPDATE dialogue_work SET status='unknown' WHERE turn=? AND actor=?", (key, self.other))
            self.add(db, 4, at=2000)
        full = self.read()
        self.assertIs(full["actionAllowed"], False)
        self.assertEqual(full["summary"], dict(turns=3, notes=1, lookups=1, answered=1, queued=0, running=0,
                                              unknown=1, cancelled=0, measured=1, prompt=12, completion=4, elapsedMs=40))
        self.assertEqual([r["turn"] for r in full["rows"]], [4, 3, 2])
        for private in ("本机笔记原文", "回复原文", "不外露"):
            self.assertNotIn(private, str(full))
        actual = self.read(actor=self.member, room=self.room)
        self.assertEqual(actual["summary"]["turns"], 1)
        self.assertEqual(actual["summary"]["unknown"], 0)
        self.assertEqual([j["name"] for j in actual["rows"][0]["jobs"]], ["甲"])
        other = self.read(actor=self.other)
        self.assertIsNone(other["summary"]["prompt"])
        self.assertIsNone(other["rows"][0]["jobs"][0]["elapsedMs"])
        self.assertEqual(self.read(room=str(uuid4()))["rows"], [])
        with TemporaryDirectory() as root:
            other_host = open_space(Path(root), create=True)
            with other_host.deliberations._db(write=True) as db:
                store.setup(db)
            isolated = activity.handle(other_host, dict(self.window, room=self.room))
            self.assertEqual(isolated["rows"], [])
            self.assertEqual(isolated["summary"]["turns"], 0)

    def test_pagination_and_concurrent_reads(self):
        with self.host.deliberations._db(write=True) as db:
            for rev in range(store.PAGE + 2):
                self.add(db, rev)
        with ThreadPoolExecutor(2) as pool:
            one, two = pool.map(lambda _: self.read(), range(2))
        self.assertEqual(one, two)
        self.assertEqual(len(one["rows"]), store.PAGE)
        with self.host.deliberations._db(write=True) as db:
            self.add(db, store.PAGE+2)
        page = self.read(before=one["next"])
        self.assertEqual([r["turn"] for r in page["rows"]], [2, 1])
        self.assertIsNone(page["next"])

    def test_incomplete_measurement_and_non_final_states(self):
        with self.host.deliberations._db(write=True) as db:
            self.add(db, 0, "each")
            db.execute("UPDATE dialogue_work SET status='answered',result='{}' WHERE actor=?", (self.member,))
        full = self.read()
        self.assertEqual(full["summary"]["answered"], 1)
        self.assertEqual(full["summary"]["queued"], 1)
        self.assertEqual(full["summary"]["measured"], 0)
        self.assertIsNone(full["summary"]["completion"])

    def test_contributions_scope_and_current_marks(self):
        room = self.room
        with self.host.deliberations._db(write=True) as db:
            self.add(db, 0)
            key = self.add(db, 1, "ask")
            receipt = store.encode(dict(prompt=20, completion=5, elapsedMs=23, text="回复原文"))
            db.execute("UPDATE dialogue_work SET status='answered',result=? WHERE turn=?", (receipt, key))
            for rev in range(2, store.PAGE+2):
                self.add(db, rev)
            self.add(db, store.PAGE+2, "ask", at=2000)
            self.room = str(uuid4())
            self.add(db, 0, "each")
            db.execute("UPDATE dialogue_work SET status='cancelled' WHERE actor=?", (self.other,))
        mark = dict(room=room, turn=key, actor=self.member, saved=True, version=0, rating="useful")
        dialogue_marks.handle(self.host, mark)
        self.assertNotIn("contributions", self.read())
        page = self.read(room=room, contributions=True)
        self.assertIsNotNone(page["next"])
        self.assertNotIn("本机笔记原文", str(page))
        self.assertNotIn("回复原文", str(page))
        self.assertEqual(page["contributions"], [dict(actor=self.member, name="甲", assigned=1, named=1,
            answered=1, queued=0, running=0, unknown=0, cancelled=0, useful=1, check=0,
            measured=1, prompt=20, completion=5, elapsedMs=23)])
        dialogue_marks.handle(self.host, dict(mark, version=1, rating="check"))
        rows = self.read(actor=self.member, contributions=True)["contributions"]
        self.assertEqual(rows, [dict(page["contributions"][0], useful=0, check=1, assigned=2, queued=1)])
        other, = self.read(actor=self.other, contributions=True)["contributions"]
        self.assertEqual((other["named"], other["cancelled"], other["prompt"]), (0, 1, None))
        self.assertEqual(self.read(room=room, actor=self.other, contributions=True)["contributions"], [])

    def test_validate_and_revoke(self):
        self.assertEqual(activity.handle(self.host, None)["rows"], [])
        for bad in [{}, [], dict(start=0, end=10**9), dict(self.window, before=False), dict(self.window, owner="x"),
                    dict(self.window, contributions=1),
                    dict(self.window, room=None), dict(self.window, actor="甲"), dict(start=True, end=10)]:
            with self.assertRaises(store.Conflict):
                activity.handle(self.host, bad)
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        with self.assertRaises(Refusal):
            self.read()
