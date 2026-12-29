"""Owner-authenticated goal_web, unchanged V9 text payload, offline authority fixtures."""
from contextlib import closing
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from . import test_project_host


class ProjectMount(unittest.TestCase):
    def test_reopening_cannot_restore_resources(self):
        case = test_project_host.Project()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.inventory(2, 2)
        gid = case.core.submit(case.ref, request_id="revoked")["id"]
        org = case.wb.org(gid)
        self.assertTrue(org.configure(resources=[])["ok"])
        frozen = org.store.state.read_bytes()
        case.wb.org(gid).snapshot(gid)
        self.assertEqual(org.store.state.read_bytes(), frozen)
        case.core.advance(gid)
        self.assertEqual(org.store.load()["resources"], [])
        self.assertEqual(len(case.raw()), 2)

    def test_retry_after_project_directory_changed(self):
        from batch2_protocol import Refusal
        case = test_project_host.Project()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.inventory(2, 2)
        old = case.core.submit(case.ref, request_id="stable")
        case.core.close()
        case.project = case.root / "other"
        case.project.mkdir()
        case.open()
        with self.assertRaises(Refusal):
            case.core.submit(case.ref, request_id="stable")
        with self.assertRaises(Refusal):
            case.core.view(old["id"])
        self.assertEqual(len(case.raw()), 2)

    def test_v9_text(self):
        from orca.goal_web import Handler
        case = test_project_host.Project()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.inventory(2, 2)
        cfg = case.root / "config.json"
        cfg.write_text(json.dumps(dict(version=1, dataDir=str(case.root), goals=[], db=str(case.root / "db"))))
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.auth = b"Bearer local-owner"
            server.config = cfg
            server.stage_e_project_host = case.core
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def post(text, owner=True):
                with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=30)) as conn:
                    headers = {"Origin": f"http://127.0.0.1:{server.server_port}", "Content-Type": "application/json"}
                    if owner:
                        headers["Authorization"] = "Bearer local-owner"
                    conn.request("POST", "/api/stage-e/goals", json.dumps(dict(text=text, requestId="v9")), headers)
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())

            try:
                text = case.resolve(case.ref)["objective"]
                self.assertEqual(post(text, False)[0], 403)
                self.assertEqual(post(text)[0], 403)
                case.core.plan_for_text = lambda scope, goal: case.ref
                self.assertEqual(post(text + "并发布")[0], 403)
                self.assertEqual(case.raw(), [])
                status, view = post(text)
                self.assertEqual(status, 200, view)
                self.assertEqual(post(text)[1]["id"], view["id"])
                case.core.authorize_plan = lambda *_: False
                self.assertEqual(post(text)[0], 403)
                self.assertEqual(len(case.raw()), 2)
            finally:
                server.shutdown()
                thread.join()
