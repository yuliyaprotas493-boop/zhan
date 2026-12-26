"""Real Rust file effect in an isolated workspace. No provider or shell tool."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from stage_e import execution, routes
from stage_e.orchestrator import Workbench
from stage_e.test_batch1_independent import one_write


class Flow(unittest.TestCase):
    def test_reconnect_transfer_verify_and_read_only_refresh(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, GENAI_SPANS_DB=tmp + "/test.sqlite"), \
                patch("stage_e.model_select.resolve_route", return_value=(None, {"reason": "offline"})), \
                patch.object(execution, "invoke", wraps=execution.invoke) as invoke:
            root = Path(tmp) / "workspaces"
            original = Workbench(root, one_write)
            base = "/api/stage-e/"
            body = {"requestId": "intent.a", "text": "整理本周工作清单"}
            first = routes.post(original, base + "goals", body)[1]
            self.assertTrue(first["task_passed"], first)
            gid = first["id"]
            wb = Workbench(root, one_write)
            path = base + "workspaces/" + gid
            self.assertEqual(routes.post(wb, base + "goals", body)[1]["id"], gid)
            self.assertEqual(routes.post(wb, base + "goals", dict(body, text="改口"))[0], 409)
            status, view, _ = routes.post(wb, path+"/handoff", {})
            self.assertEqual(status, 200, view)
            self.assertNotEqual(view["handoff"]["fromSession"], view["handoff"]["toSession"])
            self.assertEqual(view["handoff"]["rerunCompletedUnits"], [])
            self.assertEqual(view["executionFacts"]["handoffs"], 1)
            self.assertEqual(view["executionFacts"]["firstInvocation"], first["executionFacts"]["firstInvocation"])
            self.assertEqual(invoke.call_count, 1)
            self.assertEqual(routes.post(wb, path+"/verify", {})[1]["verdict"], "PASS")

            def snapshot():
                return {f: (f.stat().st_mtime_ns, f.stat().st_size) for f in root.rglob("*") if f.is_file()}

            baseline = snapshot()
            for _ in range(5):
                self.assertTrue(routes.get(wb, path)[1]["task_passed"])
                self.assertEqual(routes.get(wb, path+"/verify")[1]["verdict"], "PASS")
            self.assertEqual(snapshot(), baseline)
            self.assertEqual(invoke.call_count, 1)
            (root / gid / "files" / "work" / gid / "goal.txt").write_text("changed")
            self.assertNotEqual(routes.get(wb, path+"/verify")[1]["verdict"], "PASS")
            self.assertEqual(routes.post(wb, path+"/handoff", {})[0], 409)
            self.assertNotEqual(routes.post(wb, base + "goals", dict(body, requestId="intent.b"))[1]["id"], gid)
            self.assertEqual(invoke.call_count, 2)
