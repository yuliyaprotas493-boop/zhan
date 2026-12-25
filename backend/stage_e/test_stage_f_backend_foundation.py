"""T-18 backend foundation tests (zero LLM, zero spend): plain fallback declaration, truthful declaration origin,
structured Table/Diff/Chart payloads, and same-origin session reuse with the 403 boundary preserved."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from stage_e import session_reuse, view_foundation  # noqa: E402
from stage_e.orchestrator import Workbench  # noqa: E402
from stage_e.views import declare  # noqa: E402


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def req(url, method="GET", headers=None, body=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def no_route_env(tmp: Path) -> dict:
    env = dict(os.environ)
    env.pop("STAGE_E_TEST_API_KEY", None)
    env["STAGE_E_MODEL_ROUTE_FILE"] = str(tmp / "missing-route.json")
    env["CONSOLE_DATA_DIR"] = str(tmp)
    env["PYTHONPATH"] = str(BACKEND)
    return env


class FallbackAndProvenance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = dict(os.environ)
        os.environ.update(no_route_env(Path(self.tmp.name)))

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old)
        self.tmp.cleanup()

    def test_fallback_declaration_has_no_developer_jargon(self):
        wb = Workbench(Path(self.tmp.name) / "ws")
        v = wb.submit("整理本周工作清单")
        v = wb.view(v["id"])
        def visible(node, out):
            if isinstance(node, dict):
                for k, x in node.items():
                    if k in ("label", "title", "text", "empty", "unit") and isinstance(x, str):
                        out.append(x)
                    visible(x, out)
            elif isinstance(node, list):
                for x in node:
                    visible(x, out)
            return out
        fb = json.dumps([visible(declare(v), []), {k: v.get(k) for k in ("planner",)}, (v.get("runtime") or {}).get("sandboxes"),
                         [r.get("sandboxLabel") for r in (v.get("runtime") or {}).get("receipts", [])],
                         v.get("continuity")], ensure_ascii=False)
        served = fb
        for word in view_foundation.FALLBACK_JARGON:
            self.assertNotIn(word, fb, word)
            self.assertNotIn(word, served, word)
        self.assertEqual(v["provenance"]["declaration"]["origin"], "fallback")

    def test_fallback_origin_is_fallback_with_detail(self):
        wb = Workbench(Path(self.tmp.name) / "ws")
        v = wb.submit("写一份会议纪要")
        d = v["provenance"]["declaration"]
        self.assertEqual(d["origin"], "fallback")
        self.assertNotEqual(d["originDetail"], "model")
        self.assertIn("本地确定性回退", v["planner"])

    def test_origin_normalization_is_truthful(self):
        self.assertEqual(view_foundation.declaration_origin({"origin": "model"})["origin"], "model")
        for o in ("local_deterministic", "protocol_test_harness", "state-projection", "external", None):
            p = view_foundation.declaration_origin({"origin": o})
            self.assertEqual(p["origin"], "fallback", o)
            self.assertEqual(p["originDetail"], o)
        p = view_foundation.declaration_origin({"origin": "model"})
        self.assertEqual(view_foundation.declaration_origin(p), {"origin": "model", "originDetail": "model"})

    def test_protocol_harness_is_not_labelled_model(self):
        from stage_e.protocol_harness import ProtocolHarness
        plan = None
        with ProtocolHarness([]) as h:
            f = h.route_file(Path(self.tmp.name) / "h.json")
            os.environ["STAGE_E_MODEL_ROUTE_FILE"] = str(f)
            wb = Workbench(Path(self.tmp.name) / "ws-h")
            v = wb.submit("整理本周工作清单")
            del plan
        d = v["provenance"]["declaration"]
        self.assertEqual(d["origin"], "fallback")

    def test_model_authored_declaration_is_labelled_model(self):
        from unittest import mock
        from stage_e import model_select
        wb = Workbench(Path(self.tmp.name) / "ws-m")
        real = model_select.declaration_for

        def as_model(*a, **k):
            decl, prov = real(*a, **k)
            return decl, dict(prov, origin="model", model="stub-model-for-test")

        with mock.patch.object(model_select, "declaration_for", side_effect=as_model):
            v = wb.submit("整理本周工作清单")
        d = v["provenance"]["declaration"]
        self.assertEqual(d["origin"], "model")
        self.assertEqual(d["originDetail"], "model")

    def test_structured_views_present_and_valid(self):
        wb = Workbench(Path(self.tmp.name) / "ws-s")
        v = wb.submit("整理本周工作清单")
        sv = v["structuredViews"]
        self.assertTrue(sv["readOnly"])
        self.assertEqual([i["type"] for i in sv["items"]], ["Table", "Diff", "Chart"])
        for item in sv["items"]:
            self.assertTrue(view_foundation.validate_structured_item(item)["ok"], item)
        self.assertTrue(sv["items"][0]["rows"], "table rows come from real units")


class StructuredValidation(unittest.TestCase):
    def test_valid_payloads_pass(self):
        ok = [
            {"type": "Table", "id": "t", "title": "x", "columns": [{"key": "a", "label": "A"}], "rows": [{"a": 1}]},
            {"type": "Diff", "id": "d", "title": "x", "stateVersion": 1, "rows": [{"path": "a.txt", "change": "modified"}],
             "summary": {"created": 0, "modified": 1, "deleted": 0}},
            {"type": "Chart", "id": "c", "title": "x", "chartKind": "line", "series": [{"label": "a", "value": 2}]},
        ]
        for item in ok:
            self.assertTrue(view_foundation.validate_structured_item(item)["ok"], item)

    def test_unknown_or_unsafe_rejected(self):
        bad = [
            {"type": "Script", "id": "x"},
            {"type": "Table", "id": "t", "html": "<b>x</b>"},
            {"type": "Table", "id": "t", "rows": [{"onClick": "x"}]},
            {"type": "Diff", "id": "d", "rows": [{"path": "<script>alert(1)</script>", "change": "created"}]},
            {"type": "Chart", "id": "c", "chartKind": "iframe", "series": []},
            {"type": "Chart", "id": "c", "dangerouslySetInnerHTML": "x"},
            "not an object",
        ]
        for item in bad:
            self.assertFalse(view_foundation.validate_structured_item(item)["ok"], item)


class SessionModule(unittest.TestCase):
    def test_cookie_and_origin_rules(self):
        sid = session_reuse.issue()
        h = {"Cookie": f"a=1; stage_e_session={sid}"}
        self.assertTrue(session_reuse.session_valid(h))
        self.assertFalse(session_reuse.session_valid({"Cookie": "stage_e_session=bogus"}))
        self.assertTrue(session_reuse.same_origin_context({"Origin": "http://127.0.0.1:1"}, "127.0.0.1:1", "POST"))
        self.assertFalse(session_reuse.same_origin_context({}, "127.0.0.1:1", "POST"))
        self.assertFalse(session_reuse.same_origin_context({"Sec-Fetch-Site": "same-origin"}, "127.0.0.1:1", "POST"))
        self.assertTrue(session_reuse.same_origin_context({"Sec-Fetch-Site": "same-origin"}, "127.0.0.1:1", "GET"))
        self.assertFalse(session_reuse.same_origin_context({"Sec-Fetch-Site": "cross-site"}, "127.0.0.1:1", "GET"))
        self.assertFalse(session_reuse.same_origin_context({"Origin": "http://evil.test"}, "127.0.0.1:1", "GET"))
        c = session_reuse.set_cookie_header(sid)
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/api"):
            self.assertIn(flag, c)
        session_reuse.revoke(sid)
        self.assertFalse(session_reuse.session_valid(h))


class _ServerCase(unittest.TestCase):
    kind = "standalone"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.port = free_port()
        env = no_route_env(root)
        if cls.kind == "standalone":
            cmd = [sys.executable, "-m", "stage_e.server", "--port", str(cls.port), "--workspace", str(root / "ws"),
                   "--token", "t18-local-test-token"]
            cls.key = "t18-local-test-token"
        else:
            data = root / "data"
            data.mkdir()
            cfg = root / "goals.json"
            cfg.write_text(json.dumps(dict(version=1, db=str(root / "db.sqlite"), dataDir=str(data), goals=[])))
            cmd = [sys.executable, str(REPO / "backend/orca/goal_web.py"), str(cfg), "--port", str(cls.port)]
        cls.proc = subprocess.Popen(cmd, cwd=str(BACKEND if cls.kind == "standalone" else REPO), env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.base = "http://127.0.0.1:%d" % cls.port
        cls.host = "127.0.0.1:%d" % cls.port
        for _ in range(150):
            try:
                urllib.request.urlopen(cls.base + "/api/stage-e/health", timeout=1).read()
                break
            except urllib.error.HTTPError:
                break
            except Exception:
                if cls.proc.poll() is not None:
                    raise RuntimeError("server exited: " + cls.proc.stdout.read())
                time.sleep(0.1)
        if cls.kind != "standalone":
            cls.key = (root / "data" / ".goal-web-key").read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.tmp.cleanup()

    def bearer(self, **extra):
        h = {"Authorization": "Bearer " + self.key}
        h.update(extra)
        return h

    def bootstrap(self):
        code, hd, body = req(self.base + "/api/stage-e/session", "POST",
                             self.bearer(Origin="http://" + self.host, **{"Content-Type": "application/json"}), {})
        self.assertEqual(code, 200, body)
        sc = hd.get("Set-Cookie", "")
        self.assertIn("HttpOnly", sc)
        self.assertIn("SameSite=Strict", sc)
        return sc.split(";")[0]

    def test_session_bootstrap_requires_bearer_and_same_origin(self):
        url = self.base + "/api/stage-e/session"
        js = {"Content-Type": "application/json"}
        self.assertEqual(req(url, "POST", dict(js, Origin="http://" + self.host), {})[0], 403)
        self.assertEqual(req(url, "POST", self.bearer(Origin="http://evil.test", **js), {})[0], 403)
        if self.kind != "standalone":
            self.assertEqual(req(url, "POST", self.bearer(**js), {})[0], 403)  # missing Origin mutation

    def test_same_origin_cookie_reuse_and_rejections(self):
        cookie = self.bootstrap()
        so = "http://" + self.host
        # GET with cookie, same-origin evidence
        self.assertEqual(req(self.base + "/api/stage-e/health", headers={"Cookie": cookie})[0], 200)
        code, _, _ = req(self.base + "/api/stage-e/workspaces", headers={"Cookie": cookie, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(code, 200)
        code, _, _ = req(self.base + "/api/stage-e/workspaces", headers={"Cookie": cookie, "Origin": so})
        self.assertEqual(code, 200)
        # GET with cookie but no same-origin evidence, or cross-site
        self.assertEqual(req(self.base + "/api/stage-e/workspaces", headers={"Cookie": cookie})[0], 403)
        self.assertEqual(req(self.base + "/api/stage-e/goals",
                             headers={"Cookie": cookie, "Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(req(self.base + "/api/stage-e/goals",
                             headers={"Cookie": cookie, "Origin": "http://evil.test"})[0], 403)
        # unauthenticated and forged cookie
        self.assertEqual(req(self.base + "/api/stage-e/goals")[0], 403)
        self.assertEqual(req(self.base + "/api/stage-e/goals",
                             headers={"Cookie": "stage_e_session=forged", "Sec-Fetch-Site": "same-origin"})[0], 403)
        # wrong explicit bearer is not rescued by a valid cookie
        self.assertEqual(req(self.base + "/api/stage-e/workspaces", headers={
            "Cookie": cookie, "Authorization": "Bearer wrong", "Sec-Fetch-Site": "same-origin"})[0], 403)
        # POST mutation with cookie: same-origin JSON accepted
        js = {"Content-Type": "application/json", "Cookie": cookie}
        code, _, body = req(self.base + "/api/stage-e/goals", "POST", dict(js, Origin=so), {"text": "整理本周工作清单"})
        self.assertEqual(code, 200, body)
        view = json.loads(body)
        self.assertEqual(view["provenance"]["declaration"]["origin"], "fallback")
        self.assertIn("structuredViews", view)
        # POST mutation: cross-origin / missing Origin / unauthenticated rejected
        self.assertEqual(req(self.base + "/api/stage-e/goals", "POST", dict(js, Origin="http://evil.test"),
                             {"text": "x"})[0], 403)
        self.assertEqual(req(self.base + "/api/stage-e/goals", "POST", js, {"text": "x"})[0], 403)
        self.assertEqual(req(self.base + "/api/stage-e/goals", "POST", {"Content-Type": "application/json", "Origin": so},
                             {"text": "x"})[0], 403)
        # a cookie cannot mint a new session
        self.assertEqual(req(self.base + "/api/stage-e/session", "POST", dict(js, Origin=so), {})[0], 403)
        # ending the session revokes it
        code, _, _ = req(self.base + "/api/stage-e/session", "POST", dict(js, Origin=so), {"end": True})
        self.assertEqual(code, 200)
        self.assertEqual(req(self.base + "/api/stage-e/goals",
                             headers={"Cookie": cookie, "Sec-Fetch-Site": "same-origin"})[0], 403)
        # bearer auth unchanged
        self.assertEqual(req(self.base + "/api/stage-e/workspaces", headers=self.bearer())[0], 200)


class StandaloneServerSession(_ServerCase):
    kind = "standalone"


class GoalWebMountSession(_ServerCase):
    kind = "goal_web"


if __name__ == "__main__":
    unittest.main()
