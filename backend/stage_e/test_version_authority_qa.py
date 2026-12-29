"""ZM-09 negative contract on ordinary, explicitly authorized loopback projects."""
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from unittest import TestCase

from . import test_idea_authority_qa as qa


class Ordinary(TestCase):
    def test_no_implicit_versioning_for_private_or_ordinary_project(self):
        desk = qa.FollowUps()
        self.addCleanup(desk.doCleanups)
        desk.setUp()
        self.assertNotIn("versioning", desk.call(qa.DESK)["projectShelf"])
        desk.idea()
        key = desk.create("隔离测试账户 · 普通工程")
        gid = desk.order()
        turn = desk.call(qa.DESK)["projectShelf"]
        self.assertNotIn("versioning", turn)
        self.assertNotIn("basedOn", turn)
        # This ordinary order has no trial nor receipt. Example request values
        # are not a trial, signature, or acceptance, and are never saved.
        body = dict(session=turn["session"], goal=gid, title="隔离测试账户 · 续修",
                    trial=sha256(b"absent trial").hexdigest(),
                    capsuleSha256=sha256(b"absent capsule").hexdigest())
        self.refused(desk, body)
        desk.check_goal(gid, qa.ASK)
        desk.back()
        state = desk.snapshot(key)
        self.refused(desk, dict(body, session=desk.call(qa.DESK)["projectShelf"]["session"]))
        self.assertEqual(desk.snapshot(key), state)
        self.assertEqual([r["id"] for r in desk.call(qa.SHELF)["items"]], [key])
        reopened = desk.w.switch("reopen", desk.inspect(key, 1), "project")
        self.assertNotIn("basedOn", reopened["projectShelf"])
        self.assertEqual([g["id"] for g in reopened["workspaces"]], [gid])
        desk.check_goal(gid, qa.ASK)

    def refused(self, desk, body):
        for operation in ("preview", "create"):
            payload = body if operation == "preview" else dict(body, preview=sha256(b"missing").hexdigest())
            path = qa.loop.PREFIX + qa.SHELF + "/versions/" + operation
            with closing(HTTPConnection("127.0.0.1", desk.w.port, timeout=45)) as connection:
                connection.request("POST", path, json.dumps(payload), {
                    "Origin": f"http://127.0.0.1:{desk.w.port}",
                    "Content-Type": "application/json", "Cookie": desk.w.cookie})
                with connection.getresponse() as reply:
                    self.assertIn(reply.status, (403, 404, 409))
                    self.assertFalse({"launch", "preview", "basedOn"}.intersection(json.loads(reply.read())))
