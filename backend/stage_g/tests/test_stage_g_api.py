"""Stage G API stability: malformed ids, bad bodies, ordering, read-only GETs, concurrent reads."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "orca"))


def free_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def snapshot(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        st = p.stat()
        out[str(p.relative_to(root))] = (st.st_mtime_ns, st.st_size if p.is_file() else None)
    return out


class StageGApiStability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data = root / "data"
        cls.data.mkdir()
        cls.ws = root / "ws"
        cls.ws.mkdir()
        cls.config = root / "goals.json"
        cls.config.write_text(json.dumps(dict(version=1, db=str(root / "db.sqlite"), dataDir=str(cls.data), goals=[])))
        cls.port = free_port()
        env = dict(os.environ, STAGE_G_AUTHORIZED_WORKSPACES=str(cls.ws))
        cls.proc = subprocess.Popen([sys.executable, str(REPO / "backend/orca/goal_web.py"), str(cls.config),
                                     "--port", str(cls.port)], cwd=str(REPO), env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/", timeout=1).read()
                break
            except Exception:
                if cls.proc.poll() is not None:
                    raise RuntimeError(cls.proc.stdout.read())
                time.sleep(0.1)
        cls.key = (cls.data / ".goal-web-key").read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.tmp.cleanup()

    def req(self, path, method="GET", body=None, raw=None):
        h = {"Authorization": "Bearer " + self.key}
        data = None
        if method == "POST":
            h["Origin"] = self.base
            h["Content-Type"] = "application/json"
            data = raw if raw is not None else json.dumps(body if body is not None else {}).encode()
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_empty_data_dir_and_get_is_read_only(self):
        sg = self.data / "stage-g"
        self.assertFalse(sg.exists())
        before = snapshot(self.data)
        for path in ("/api/stage-g/orgs", "/api/stage-g/benchmarks", "/api/stage-g/capabilities?live=0",
                     "/api/stage-g/orgs/none"):
            code, body = self.req(path)
            self.assertIn(code, (200, 404), path)
            self.assertIsInstance(body, dict)
        code, body = self.req("/api/stage-g/orgs")
        self.assertEqual((code, body), (200, {"orgs": []}))
        self.assertEqual(snapshot(self.data), before)
        self.assertFalse(sg.exists())

    def test_malformed_org_id_is_clean_json(self):
        for bad in ("..", "../x", "a/b", "%2e%2e", "x" * 200, "bad%20id", ".hidden"):
            code, body = self.req("/api/stage-g/orgs/" + bad)
            self.assertIn(code, (400, 404), bad)
            self.assertIn("error", body)

    def test_post_rejects_invalid_json_oversized_and_missing_fields(self):
        sg = self.data / "stage-g"
        before_names = sorted(p.name for p in sg.iterdir()) if sg.exists() else []
        code, body = self.req("/api/stage-g/orgs", "POST", raw=b"{not json")
        self.assertEqual(code, 400)
        self.assertIn("error", body)
        code, body = self.req("/api/stage-g/orgs", "POST", raw=b"x" * 1_000_001)
        self.assertEqual(code, 400)
        self.assertIn("error", body)
        code, body = self.req("/api/stage-g/orgs", "POST", body={})
        self.assertEqual(code, 400)
        code, body = self.req("/api/stage-g/orgs", "POST", body={"goal": "g", "sourceDir": str(self.ws),
                                                                "orgId": "../escape"})
        self.assertEqual(code, 400)
        code, body = self.req("/api/stage-g/orgs", "POST", body={"goal": "g", "sourceDir": str(self.ws),
                                                                "maxSteps": "nope"})
        self.assertEqual(code, 400)
        after_names = sorted(p.name for p in sg.iterdir()) if sg.exists() else []
        self.assertEqual(after_names, before_names)
        self.assertFalse((self.data / "escape").exists())

    def test_list_order_is_deterministic_and_concurrent_reads_agree(self):
        sg = self.data / "stage-g"
        for name in ("org-c", "org-a", "org-b"):
            (sg / name).mkdir(parents=True, exist_ok=True)
            (sg / name / "org.json").write_text(json.dumps({"orgId": name, "status": "accepted"}))
        first = self.req("/api/stage-g/orgs")
        self.assertEqual([o["orgId"] for o in first[1]["orgs"]], ["org-a", "org-b", "org-c"])
        before = snapshot(sg)
        results = []

        def read():
            results.append(self.req("/api/stage-g/orgs"))
            results.append(self.req("/api/stage-g/orgs/org-b"))

        threads = [threading.Thread(target=read) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        lists = [r for r in results if "orgs" in r[1]]
        details = [r for r in results if r[1].get("orgId") == "org-b"]
        self.assertEqual(len(lists), 6)
        self.assertTrue(all(r == first for r in lists))
        self.assertEqual(len(details), 6)
        self.assertTrue(all(r[0] == 200 for r in details))
        self.assertEqual(snapshot(sg), before)


if __name__ == "__main__":
    unittest.main()


class StageGSessionCookiePath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data = root / "data"
        cls.data.mkdir()
        cls.config = root / "goals.json"
        cls.config.write_text(json.dumps(dict(version=1, db=str(root / "db.sqlite"), dataDir=str(cls.data), goals=[])))
        cls.port = free_port()
        env = dict(os.environ)
        env.pop("STAGE_G_AUTHORIZED_WORKSPACES", None)
        env.pop("STAGE_E_TEST_API_KEY", None)
        cls.proc = subprocess.Popen([sys.executable, str(REPO / "backend/orca/goal_web.py"), str(cls.config),
                                     "--port", str(cls.port)], cwd=str(REPO), env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/", timeout=1).read()
                break
            except Exception:
                if cls.proc.poll() is not None:
                    raise RuntimeError(cls.proc.stdout.read())
                time.sleep(0.1)
        cls.key = (cls.data / ".goal-web-key").read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.tmp.cleanup()

    def call(self, path, method="GET", headers=None, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_session_cookie_path_covers_stage_g_reads(self):
        code, headers, _ = self.call("/api/stage-e/session", "POST", {
            "Authorization": "Bearer " + self.key,
            "Origin": self.base,
            "Content-Type": "application/json",
        }, {})
        self.assertEqual(code, 200)
        cookie = headers.get("Set-Cookie") or ""
        self.assertIn("Path=/api", cookie)
        self.assertNotIn("Path=/api/stage-e", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        pair = cookie.split(";", 1)[0]
        self.assertTrue(pair.startswith("stage_e_session="))
        paths = ("/api/stage-g/capabilities?live=0", "/api/stage-g/orgs", "/api/stage-g/benchmarks")
        for path in paths:
            code, _, _ = self.call(path, headers={
                "Cookie": pair,
                "Sec-Fetch-Site": "same-origin",
            })
            self.assertEqual(code, 200, path)
            code, _, _ = self.call(path)
            self.assertEqual(code, 403, path)
