"""两个真实回环入口；临时项目、离线任命、真实 Rust 回执，无模型、无审核签名。"""
import json
import threading
import time
from http.client import HTTPConnection
from unittest import TestCase
from unittest.mock import patch

from . import server, session_reuse, test_project_host


class Events(TestCase):
    def setUp(self):
        c = self.case = test_project_host.Project()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.inventory(2, 2)
        self.enterContext(patch("stage_e.event_stream.HEARTBEAT", 0.2))

    def submit(self):
        c = self.case
        self.gid = c.core.submit(c.ref, request_id="events")["id"]
        self.assertEqual(len(c.raw()), 2)

    def connect(self, mounted=False, cookie=None, ordinary=False):
        c = self.case
        if mounted:
            from orca.goal_web import Handler
            srv = server.QuietServer(("127.0.0.1", 0), Handler)
            srv.auth = b"Bearer local"
            srv.stage_e_project_host = c.core
            srv.config = c.root / "config.json"
            srv.config.write_text(json.dumps(dict(version=1, dataDir=str(c.root), goals=[], db=str(c.root / "db"))))
        else:
            wb = server.Workbench(c.root / "ordinary") if ordinary else c.wb
            hub = server.Hub()
            wb.listeners.append(hub.publish)
            srv = server.QuietServer(("127.0.0.1", 0), server.make_handler(wb, "local", hub))
            srv.stage_e_hub = hub
        thread = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(srv.shutdown)
        conn = HTTPConnection(*srv.server_address, timeout=4)
        self.addCleanup(conn.close)
        path = "/api/stage-e/events"
        conn.request("GET", path)
        denied = conn.getresponse()
        self.assertEqual(denied.status, 403)
        denied.read()
        if cookie:
            conn.request("GET", path, headers={"Cookie": session_reuse.COOKIE + "=" + cookie,
                                              "Sec-Fetch-Site": "same-origin"})
        else:
            conn.request("GET", path + "?token=local")
        self.response = conn.getresponse()
        self.addCleanup(self.response.close)
        self.assertEqual(self.response.status, 200)
        self.assertEqual(self.response.headers.get_content_type(), "text/event-stream")
        self.assertEqual(self.frame(), ("hello", {}))
        self.hub = srv.stage_e_hub

    def frame(self):
        first = self.response.readline()
        if first == b": keepalive\n":
            self.assertEqual(self.response.readline(), b"\n")
            return None
        self.assertTrue(first.startswith(b"event: "), first)
        data = self.response.readline()
        self.assertTrue(data.startswith(b"data: "))
        self.assertEqual(self.response.readline(), b"\n")
        return first.decode().strip()[7:], json.loads(data[6:])

    def assert_drained(self):
        until = time.monotonic() + 3
        while self.hub.subs and time.monotonic() < until:
            time.sleep(.02)
        self.assertEqual(self.hub.subs, [])

    def project(self, mounted):
        self.submit()
        self.connect(mounted)
        c = self.case
        c.wb.event(self.gid, "private", source="must not leave")
        self.assertEqual(self.frame(), ("change", {"goalId": self.gid}))
        allow = c.core.authorize_plan
        checked = threading.Event()

        def failed(*args):
            checked.set()
            raise RuntimeError("private error")

        for decision in (lambda *_: checked.set() or False, failed):
            checked.clear()
            c.core.authorize_plan = decision
            c.wb.event(self.gid, "hidden")
            self.assertTrue(checked.wait(2))
            self.assertIsNone(self.frame())
        c.core.authorize_plan = allow
        self.hub.publish({"goalId": "absent"})
        c.wb.event(self.gid, "refresh")
        self.assertEqual(self.frame(), ("change", {"goalId": self.gid}))
        self.response.close()
        self.assert_drained()

    def test_mount(self):
        self.project(True)

    def test_standalone(self):
        self.project(False)

    def test_private_edits_and_revocation_only_emit_refresh_hints(self):
        from .deliberations import Deliberations

        host = self.case.core
        host.roster_ref = self.case.ref
        granted = [True]
        host.check_discussion_grant = lambda: granted[0]
        host.deliberations = Deliberations(host, create=True)
        self.connect()

        def signal(name):
            for _ in range(6):
                frame = self.frame()
                if frame:
                    self.assertEqual(frame, (name, {}))
                    return
            self.fail("missing private journal notification")

        note = host.deliberations.record("", dict(text="私密细节", requestId="event-a"))
        signal("notes")
        host.deliberations.record(note["id"], dict(kind="withdraw", expectedRevision=1, requestId="event-b"))
        signal("notes")
        granted[0] = False
        signal("discussions")
        self.assertIsNone(self.frame())
        self.assertIsNone(self.frame())
        granted[0] = True
        signal("discussions")

    def test_real_submission(self):
        self.connect(mounted=True)
        self.submit()
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            frame = self.frame()
            if frame:
                self.assertEqual(frame, ("change", {"goalId": self.gid}))
                return
        self.fail("expected at least one project refresh")

    def test_revoked_session(self):
        self.submit()
        sid = session_reuse.issue()
        self.addCleanup(session_reuse.revoke, sid)
        self.connect(mounted=True, cookie=sid)
        session_reuse.revoke(sid)
        self.case.wb.event(self.gid, "private")
        self.assertEqual(self.response.read(), b"")
        self.assert_drained()

    def test_ordinary(self):
        self.connect(ordinary=True)
        rec = {"goalId": "ordinary", "kind": "update", "at": 100}
        self.hub.publish(rec)
        self.assertEqual(self.frame(), ("change", rec))
        self.response.close()
        self.assert_drained()
