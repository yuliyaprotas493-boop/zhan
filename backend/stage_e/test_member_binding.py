import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from members.port import build_port, VERSION
from stage_e import routes, execution
from stage_e.member_binding import MemberBinding
from stage_e.orchestrator import Workbench
from stage_e.test_batch1_independent import one_write


class BoundFlow(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(self.root / "test.db")))
        self.refs = {}
        self.port = build_port(root=self.root, deps={"resolve":self.refs.__getitem__})
        self.db = self.port.registry("org")
        self.mid = self.db.create_member("worker", "test")["member_id"]
        self.db.activate_member(self.mid)
        self.binding = MemberBinding(self.port, org_id="org", project_id="project", select=self.select)
        self.wb = Workbench(self.root/"goals", one_write, member_binding=self.binding)
        self.real_invoke = execution.invoke
        self.invoke = self.enterContext(patch.object(execution, "invoke", wraps=execution.invoke))

    def select(self, key):
        self.last_key = key
        a = self.db.assign_task(self.mid, key["project_id"], key["goal_id"],
                                unit_ref=key["unit_id"], authority_ref="host")
        self.refs["ref"] = dict(key,assignment_id=a["assignment_id"], runtime_id="local",model_id="rust")
        self.grant = self.port.handle(dict(v=VERSION,op="acquire",key=key,data={
            "assignment_ref":"ref","member_id":self.mid,"expected_epoch":0}))["data"]
        return self.grant

    def test_real_receipt_and_retry(self):
        body = {"text":"记录本次测试","requestId":"bound.1"}
        for _ in range(2):
            code,view,_ = routes.post(self.wb,"/api/stage-e/goals",body)
            self.assertEqual(code,200,view)
            self.assertTrue(view["task_passed"])
        self.assertEqual(self.invoke.call_count,1)
        meta = self.wb.meta(view["id"])
        self.assertNotIn(self.grant["control_lease_id"],json.dumps(meta))
        info, = meta["memberEffects"].values()
        self.assertEqual(info["member_id"],self.mid)
        self.assertEqual(self.db.get_fact(info["fact_id"])["outcome"],"succeeded")

    def test_missing_control_never_sends(self):
        self.binding.select = lambda key: None
        with self.assertRaises(ValueError):
            self.wb.submit("记录本次测试")
        self.invoke.assert_not_called()

    def test_late_result_does_not_advance(self):
        real = self.real_invoke

        def release_before_reply(*args, **kwargs):
            receipt = real(*args, **kwargs)
            result = self.port.handle(dict(v=VERSION,op="release",key=self.last_key,data=self.grant))
            self.assertEqual(result["status"],"ok")
            return receipt

        self.invoke.side_effect = release_before_reply
        body = {"text":"record", "requestId":"late.1"}
        code,_,_ = routes.post(self.wb,"/api/stage-e/goals",body)
        self.assertEqual(code,409)
        meta = self.wb.meta(self.last_key["goal_id"])
        self.assertEqual(meta["status"],"needs_reconcile")
        info, = meta["memberEffects"].values()
        self.assertTrue(self.db.get_fact(info["fact_id"])["late"])
        routes.post(self.wb,"/api/stage-e/goals",body)
        self.assertEqual(self.invoke.call_count,1)
