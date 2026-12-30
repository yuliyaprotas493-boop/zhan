"""Isolated personal reply reservations. No pretend deliveries or model responses."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue, personal_space, room_jobs
from .dialogue_store import Conflict
from .project_routes import dispatch
from .routes import PREFIX
from .test_dialogue_incidents import PRIVATE, reserve


class Jobs(TestCase):
    def setUp(self):
        home=Path(self.enterContext(TemporaryDirectory()))
        self.host=personal_space.open_space(home,create=True)
        self.enterContext(dialogue.opened(self.host))
        self.service=self.host.dialogue
        self.service.start()

    def page(self,**kw):
        return self.service.handle("jobs",kw)

    def test_frozen_dependencies_are_not_receipts(self):
        for mode in ("each","relay","brief"):
            req=reserve(self.service,mode)
            self.assertTrue(self.service._take())
            data=self.page(room=req["room"])
            self.assertFalse(data["actionAllowed"])
            self.assertNotIn(PRIVATE,str(data))
            self.assertNotIn(req["requestId"],str(data))
            self.assertEqual(data["counts"],dict(running=1,queued=1,unknown=0,cancelled=0,answered=0))
            row,=data["rows"]
            a,b=row["members"]
            self.assertEqual(a["after"],[])
            self.assertEqual(b["after"],[a["job"]] if mode!="each" else [])
            self.assertEqual(b["actor"],req["people"][0 if mode=="brief" else 1])
            self.service.handle("stop",{"requestId":req["requestId"]})
            check=self.page(room=req["room"],state="unknown")
            self.assertEqual(check["counts"],dict(running=0,queued=0,unknown=1,cancelled=1,answered=0))
            self.assertEqual([j["state"] for j in check["rows"][0]["members"]],["unknown","cancelled"])
            self.assertEqual(self.page(room=req["room"],state="answered")["rows"],[])

    def test_whole_turn_cursor_excludes_newer_and_project_jobs(self):
        batches=[reserve(self.service) for _ in range(room_jobs._PAGE+2)]
        with self.service.check()._db(write=True) as db:
            db.execute("INSERT INTO dialogue_links(room,goal,actor) VALUES(?,?,?)",(batches[-1]["room"],str(uuid4()),batches[-1]["people"][0]))
        data=self.page()
        self.assertEqual(data["counts"]["queued"],2*(len(batches)-1))
        self.assertEqual(len(data["rows"]),room_jobs._PAGE)
        self.assertNotIn(batches[-1]["room"],str(data))
        reserve(self.service)
        older=self.page(before=data["next"])
        row,=older["rows"]
        self.assertEqual(row["room"],batches[0]["room"])
        self.assertEqual(len(row["members"]),2)
        self.assertIsNone(older["next"])
        self.assertTrue(all(len(r["members"])==2 for r in data["rows"]))

    def test_invalid_scope_request_corruption_and_grant(self):
        for body in (None,{},{"before":True},{"state":None},{"state":"ready"},{"before":0},
                     {"room":"other"},{"includeText":True}):
            status,data,mime=dispatch(self.host,PREFIX+"/dialogue/jobs",body)
            self.assertEqual((status,mime),(200 if body=={} else 409,"json"))
            self.assertFalse(data["actionAllowed"])
        reserve(self.service)
        with self.service.check()._db(write=True) as db:
            db.execute("UPDATE dialogue_work SET actor='missing' WHERE job=1")
        with self.assertRaises(Conflict):
            self.page()
        with patch.object(self.host,"personal_space",False),self.assertRaises(Refusal):
            self.page()
        with patch.object(self.host.deliberations,"authorize",return_value=False),self.assertRaises(Refusal):
            self.page()
