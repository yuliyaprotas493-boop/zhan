"""Real loopback, Rust and disk. Offline project appointments only. No review signature."""
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

if "stage_e" not in sys.modules and str(Path(__file__).resolve().parents[2] / "backend") not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parents[2] / "backend"))


class ProjectHTTP(TestCase):
    def setUp(self):
        from stage_e.test_project_host import Project
        self.case = c = Project()
        self.addCleanup(c.doCleanups)
        c.setUp()
        env = patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="",
                         GENAI_SPANS_DB=str(c.root / "spans.sqlite3"), CONSOLE_DATA_DIR=str(c.root))
        env.start()
        self.addCleanup(env.stop)
        jobs = c.hash_jobs(2, 128)
        c.per_unit = {"file-1": jobs[0]["sources"], "file-2": jobs[1]["sources"], "index": [c.index]}
        c.ref = c.store("plan", dict(objective="逐文件核对摘要", org_id="org", project_id="p",
                                     policy_version=1, jobs=jobs, index_ref=c.index))
        self.order = {"projectPlanRef": c.ref, "requestId": "offline-001"}

    def serve(self, wb):
        from stage_e import server
        handler = server.make_handler(wb, "offline-test", server.Hub())
        self.srv = server.QuietServer(("127.0.0.1", 0), handler)
        thread = Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.srv.shutdown)
        self.assertIs(self.request("/integration")["liveDispatch"], False)

    def request(self, path, body=None, expected=200):
        conn = HTTPConnection(*self.srv.server_address, timeout=30)
        try:
            data = json.dumps(body) if body is not None else None
            conn.request("GET" if body is None else "POST", "/api/stage-e" + path, data,
                         {"Authorization": "Bearer offline-test", "Content-Type": "application/json"})
            resp = conn.getresponse()
            result = json.load(resp)
            self.assertEqual(resp.status, expected, (path, result))
            return result
        finally:
            conn.close()

    def test_unconfigured(self):
        from stage_e.orchestrator import Workbench
        wb = Workbench(self.case.root / "default")
        self.serve(wb)
        self.request("/goals", self.order, 409)
        self.assertFalse(wb.list_goals())

    def test_unsigned_multi_file_and_revocation(self):
        c = self.case
        c.open()
        self.serve(c.core.workbench)
        self.request("/goals", dict(self.order, text="ignored"), 400)
        self.request("/goals", {"projectPlanRef": c.ref}, 400)
        self.assertFalse(c.raw())
        view = self.request("/goals", self.order)
        gid = view["id"]
        path = "/workspaces/" + gid
        self.assertEqual(view["status"], "awaiting_review")
        receipts = {p: p.read_bytes() for p in c.raw()}
        self.assertEqual(len(receipts), 2)
        raw = [json.loads(v) for v in receipts.values()]
        self.assertEqual({r["status"] for r in raw}, {"succeeded"})
        expected = [sha256(ch * 128).hexdigest() for ch in (b"A", b"B")]
        self.assertCountEqual([r["output"] for r in raw], expected)
        files = c.wb.gdir(gid) / "files" / "work" / gid
        for i, digest in enumerate(expected):
            self.assertEqual((files / "hash" / f"{i}.json").read_bytes(), json.dumps(digest).encode())
        self.assertEqual(self.request("/goals", self.order)["id"], gid)
        self.assertEqual(self.request(path)["status"], "awaiting_review")
        self.request(path + "/advance", [], 400)
        self.assertEqual(self.request(path + "/advance", {})["status"], "awaiting_review")
        self.assertIn("handoff", self.request(path + "/handoff", {}))
        self.assertEqual([x["id"] for x in self.request("/workspaces")["workspaces"]], [gid])
        c.core.authorize_plan = lambda *args: False
        self.request("/goals", self.order, 403)
        self.request(path, expected=403)
        for op in ("advance", "handoff"):
            self.request(path + "/" + op, {}, 403)
        self.assertFalse(self.request("/workspaces")["workspaces"])
        self.assertEqual({p: p.read_bytes() for p in c.raw()}, receipts)
        self.assertFalse((files / "manifest.json").exists())
        meta = c.wb.meta(gid)
        self.assertFalse(meta["modelCalls"])
        history = meta["delegation"]["history"]
        self.assertEqual(len(history), 2)
        self.assertCountEqual([r["invocation_id"] for r in history], [r["invocationId"] for r in raw])
        self.assertTrue(all(r["settled"] and r["phase"] == "awaiting_review" for r in history))
