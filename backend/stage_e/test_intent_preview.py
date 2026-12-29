"""Offline project intent confirmation, using actual Rust receipts and no review keys."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import routes
from .local_project import open_project


class IntentPreview(TestCase):
    objective = "生成项目文件校验清单"
    text = "请帮我生成项目文件校验清单"
    refused = (400, 403, 409)

    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="",
                                    GENAI_SPANS_DB=str(self.base / "spans.sqlite3"),
                                    CONSOLE_DATA_DIR=str(self.base / "data")))
        self.root = self.base / "workspace"
        self.host = self.project("src", self.root)

    def project(self, name, root):
        src = self.base / name
        src.mkdir()
        (src / "a.txt").write_bytes(b"first")
        (src / "b.txt").write_bytes(b"second")
        host = open_project(root, src, self.objective)
        self.addCleanup(host.close)
        host.approved_objective = self.objective
        return host

    def post(self, op, body, expected=(200,), host=None):
        code, result, _ = routes.post((host or self.host).workbench, routes.PREFIX + "/" + op, body)
        self.assertIn(code, expected, (op, code, result.get("error")))
        return result

    def receipts(self, host):
        return {p: p.read_bytes() for p in host.root.glob("units/*/runtime/receipts/*.json")}

    def assert_idle(self, host):
        self.assertFalse(host.workbench.list_goals())
        self.assertFalse(self.receipts(host))
        self.assertFalse((host.workbench.root / ".requests.sqlite3").exists())

    def preview(self):
        result = self.post("intent-preview", {"text": self.text})
        self.assertEqual(result["objective"], self.objective)
        self.assertEqual(result["files"], 2)
        self.assertIsInstance(result["confirmation"], str)
        self.assertTrue(result["confirmation"])
        self.assertNotIn(str(self.base), json.dumps(result))
        self.assert_idle(self.host)
        return dict(text=self.text, requestId="intent-1", confirmation=result["confirmation"])

    def test_preview_has_no_execution_and_confirmed_order_replays_once(self):
        order = self.preview()
        view = self.post("goals", order)
        self.assertEqual(view["status"], "awaiting_review")
        self.assertEqual(view["text"], self.text)
        meta = self.host.workbench.meta(view["id"])
        self.assertEqual(meta["text"], self.text)
        self.assertFalse(meta["modelCalls"])
        original = self.receipts(self.host)
        self.assertEqual(len(original), 2)
        self.assertTrue(all(json.loads(data)["status"] == "succeeded" for data in original.values()))
        alternate = "请生成项目文件校验清单"
        new = self.post("intent-preview", {"text": alternate})
        self.assertNotEqual(new["confirmation"], order["confirmation"])
        self.post("goals", dict(order, text=alternate, confirmation=new["confirmation"]), (409,))
        replay = self.post("goals", order)
        self.assertEqual(replay["id"], view["id"])
        self.assertEqual(replay["text"], self.text)
        self.assertEqual(self.receipts(self.host), original)
        self.assertEqual(len(self.host.workbench.list_goals()), 1)
        (self.root / "REVOKED").touch()
        self.post("goals", order, (403,))
        self.assertEqual(self.receipts(self.host), original)

    def test_confirmation_binds_original_intent_and_project(self):
        order = self.preview()
        token = order["confirmation"]
        changed = ("0" if token[0] != "0" else "1") + token[1:]
        for body in ({"text": self.text, "requestId": order["requestId"]},
                     dict(order, confirmation=changed), dict(order, confirmation=""),
                     dict(order, text="请生成项目文件校验清单"),
                     dict(order, text=self.text + "并发布"), dict(order, proposal={})):
            with self.subTest(fields=sorted(body)):
                self.post("goals", body, self.refused)
        with patch.object(self.host, "approved_objective", None):
            self.post("goals", order, (403,))
        other = self.project("other", self.base / "second-workspace")
        self.post("goals", order, self.refused, other)
        self.assert_idle(other)
        self.assert_idle(self.host)

    def test_scope_expansion_and_unapproved_fields(self):
        for body in ({"text": self.text + "并把结果发布到公网"},
                     {"text": self.text + "并删除原文件"},
                     {"text": self.text, "projectPlanRef": "other"},
                     {"text": self.text, "requestId": "unwanted"},
                     {"text": ""}):
            with self.subTest(body=body):
                self.post("intent-preview", body, self.refused)
        self.assert_idle(self.host)

    def test_revoked_between_preview_and_submission(self):
        order = self.preview()
        (self.root / "REVOKED").touch()
        self.post("intent-preview", {"text": self.text}, (403,))
        self.post("goals", order, (403,))
        self.assert_idle(self.host)
