"""HTTP stream and durable personal dialogue, with a real disconnect."""
import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from orca import stage_e_mount
from batch2_protocol import Refusal
from . import dialogue, event_stream, personal_space, server
from .routes import PREFIX
from .test_dialogue import new


class PersonalEvents(TestCase):
    def setUp(self):
        self.enterContext(patch.object(event_stream, "HEARTBEAT", .25))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.root, create=True)
        self.enterContext(dialogue.opened(self.host))
        srv = self.srv = server.QuietServer(("127.0.0.1", 0), server.make_handler(self.host.workbench, "local", None))
        srv.stage_e_project_host = self.host
        srv.config = self.root / "config"
        wb = stage_e_mount.workbench(srv)
        self.hub = wb.dialogue_hub
        srv.RequestHandlerClass = server.make_handler(wb, "local", self.hub)
        self.addCleanup(srv.server_close)
        worker = Thread(target=srv.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(srv.shutdown)

    def connect(self, last=None):
        conn = http.client.HTTPConnection(*self.srv.server_address, timeout=3)
        self.addCleanup(conn.close)
        headers = {"Authorization": "Bearer local"}
        if last is not None:
            headers["Last-Event-ID"] = last
        conn.request("GET", PREFIX+"/events", headers=headers)
        self.response = conn.getresponse()
        self.addCleanup(self.response.close)
        self.assertEqual(self.response.status, 200)
        self.assertEqual(self.frame(), ("hello", None))

    def frame(self):
        frame = {}
        while True:
            row = self.response.readline()
            self.assertTrue(row)
            if row == b"\n":
                break
            key, value = row.decode().strip().split(": ",1)
            self.assertIn(key, ("id","event","data"))
            frame[key] = value
        self.assertEqual(frame.pop("data"), "{}")
        return frame["event"],frame.get("id")

    def next_update(self):
        # An idle heartbeat may interleave with a real commit under CPU load.
        # It carries no id and must never hide or reorder another event.
        for _ in range(12):
            frame=self.frame()
            if frame!=("pulse",None):
                return frame
        self.fail("no event within twelve test heartbeats")

    def post(self, body):
        con = http.client.HTTPConnection(*self.srv.server_address, timeout=3)
        try:
            con.request("POST", PREFIX+"/dialogue", json.dumps(body),
                        {"Content-Type":"application/json", "Authorization":"Bearer local"})
            response = con.getresponse()
            self.assertEqual(response.status, 200)
            return json.load(response)
        finally:
            con.close()

    def test_private_hints_resume_from_real_http_cursor(self):
        self.connect()
        kind, first = self.frame()
        self.assertEqual(kind, "dialogue-sync")
        self.assertRegex(first, r"^[0-9a-f]{16}\.0$")
        original = new(text="仅限作者的话")
        self.post(original)
        # The shared discussion partition also invalidates the owner's notes.
        self.assertEqual(self.next_update(), ("notes", None))
        kind, seen = self.next_update()
        self.assertEqual((kind,seen), ("dialogue", first[:-1]+"1"))
        self.response.close()
        self.post(new())
        self.post(new())
        self.connect(seen)
        self.assertEqual(self.frame(), ("dialogue-resume", first[:-1]+"2"))
        self.assertEqual(self.frame(), ("dialogue-resume", first[:-1]+"3"))
        self.assertEqual(self.frame(), ("pulse", None))
        self.assertEqual(len(self.post(original)["turns"]),1)

    def test_invalid_cursor_and_large_gap_request_a_single_fresh_read(self):
        self.connect("other.0000")
        kind, seen = self.frame()
        self.assertEqual(kind, "dialogue-sync")
        self.response.close()
        for _ in range(33):
            self.hub.dialogue_changed()
        self.connect(seen)
        self.assertEqual(self.frame(), ("dialogue-sync", seen[:-1]+"33"))
        self.response.close()
        for last in (seen[:-1]+"99", seen[:-1]+"0"*4500, seen[:-1]+"-1", "invalid"):
            self.assertIn(b"event: dialogue-sync", self.hub.resume(last)[1])

    def test_late_request_from_before_regrant_cannot_post_or_read(self):
        old = self.host.workbench.session
        marker = self.root/"desk"/"DELIBERATIONS_REVOKED"
        marker.touch()
        with self.assertRaises(Refusal):
            self.host.check_discussion_grant()
        marker.unlink()
        self.assertTrue(self.host.check_discussion_grant())
        self.assertNotEqual(self.host.workbench.session, old)
        for method in ("GET","POST"):
            conn=http.client.HTTPConnection(*self.srv.server_address,timeout=5)
            try:
                conn.request(method,PREFIX+"/dialogue",json.dumps(new()) if method=="POST" else None,
                             {"Content-Type":"application/json","Authorization":"Bearer local",
                              "X-Zhan-Discussion-View":old})
                response=conn.getresponse()
                self.assertEqual(response.status,403)
                self.assertEqual(json.load(response)["error"],"discussion_changed")
            finally:
                conn.close()
        self.assertEqual(self.host.dialogue.handle("",None)["rooms"],[])
        self.assertEqual(len(self.post(new())["turns"]),1)

    def test_space_revocation_does_not_release_another_hint(self):
        self.connect()
        self.assertEqual(self.frame()[0], "dialogue-sync")
        (self.root/"desk"/"REVOKED").touch()
        self.hub.dialogue_changed()
        self.assertEqual(self.next_update(), ("authorization", None))
        self.assertEqual(self.response.readline(),b"")
