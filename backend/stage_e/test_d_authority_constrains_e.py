"""Stage E Round 5 · D 侧权威入口真实约束 Stage E 后续执行的集成测试。

真跑 backend/orca/goal_web.py（真实 D 目标、真实 owner key）：
- 通过 D 权威入口 POST /api/goal-control {action: command, command: "pause <rev>"} 暂停 D 目标后，
  E 在下一个执行单元之前真实停止（paused_by_authority），不偷跑；D 侧 resume 后 E 继续。
- D 侧权威账本出现计划修订（planRevision 增加，即 D 的 revise/apply 落账结果）后，E 读取修订、
  记录权威版本引用，并在修订约束下重新生成尚未执行的模型单元。
运行：PYTHONPATH=backend:backend/orca python3 -m unittest stage_e.test_d_authority_constrains_e -v
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path

ORCA = Path(__file__).resolve().parents[1] / "orca"
sys.path.insert(0, str(ORCA))

import channel_tasks  # noqa: E402
import test_mobile_goal as mobile_fixture  # noqa: E402
from stage_e.protocol_harness import ProtocolHarness  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def gated_proposal() -> dict:
    base = "work/__GOALID__/"
    return {"participants": [{"id": "author", "form": "temporary_executor"}], "units": [
        {"id": "draft", "kind": "work", "purpose": "写初稿", "participant": "author", "produces": [],
         "run": {"capabilityId": "fn.fs.write", "outputs": [base + "draft.md"],
                 "input": {"path": base + "draft.md", "content": "初稿内容"}}},
        {"id": "gate", "kind": "user_decision", "purpose": "请用户确认", "participant": "author", "dependsOn": ["draft"],
         "run": {"kind": "decision", "decisionType": "approval", "outputs": [base + "decision.json"], "prompt": "继续？"}},
        {"id": "final", "kind": "synthesis", "purpose": "写最终交付", "participant": "author", "dependsOn": ["gate"], "acceptance": ["acceptance"],
         "produces": ["final.md"],
         "run": {"capabilityId": "fn.fs.write", "outputs": [base + "final.md"],
                 "input": {"path": base + "final.md", "content": "初版结论"}}}]}


class DAuthorityConstrainsE(unittest.TestCase):
    setUp = mobile_fixture.MobileTests.setUp

    def start_web(self, route_file: Path | None = None):
        port = free_port()
        env = dict(os.environ)
        env.pop("STAGE_E_MODEL_ROUTE_FILE", None)
        if route_file:
            env["STAGE_E_MODEL_ROUTE_FILE"] = str(route_file)
        proc = subprocess.Popen([sys.executable, str(ORCA / "goal_web.py"), str(self.file), "--port", str(port)],
                                cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: (proc.terminate(), proc.wait(timeout=10)))
        import urllib.request
        for _ in range(100):
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=1).read()
                break
            except Exception:
                if proc.poll() is not None:
                    raise RuntimeError("goal_web exited")
                time.sleep(0.1)
        return port, (self.root / ".goal-web-key").read_text().strip()

    def post(self, port, key, path, body, owner=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key,
                   "Origin": "http://127.0.0.1:%d" % port}
        if owner:
            headers["X-Owner-Session"] = owner
        conn.request("POST", path, json.dumps(body), headers)
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        return r.status, data

    def owner_token(self, port, key):
        st, lst = self.post(port, key, "/api/goal-control", {"action": "list"})
        self.assertEqual(st, 200, lst)
        return lst["ownerSession"]

    def d_command(self, port, key, cmd):
        owner = self.owner_token(port, key)
        st, detail = self.post(port, key, "/api/goal-control", {"id": self.id, "action": "detail"}, owner)
        self.assertEqual(st, 200, detail)
        return self.post(port, key, "/api/goal-control", {"id": self.id, "action": "command",
                                                          "command": f"{cmd} {detail['status']['revision']}"}, owner)

    def approve_pending(self, port, key, view):
        did = next(d["id"] for d in view["decisions"] if d["pending"])
        return self.post(port, key, f"/api/stage-e/workspaces/{view['id']}/action", {"action": "approve", "decisionId": did})

    def final_file(self, gid):
        return self.root / "stage-e" / gid / "files" / "work" / gid / "final.md"

    def test_d_pause_stops_e_before_next_unit(self):
        port, key = self.start_web()
        st, v = self.post(port, key, "/api/stage-e/goals", {"text": "写一份需要审批的交付", "dGoalId": self.id,
                                                           "proposal": gated_proposal()})
        self.assertEqual(st, 200, v)
        self.assertEqual(v["status"], "awaiting_decision", v.get("kernel"))
        gid = v["id"]
        st, paused = self.d_command(port, key, "pause")
        self.assertEqual(st, 200, paused)
        self.assertEqual(paused["phase"], "paused")
        st, after = self.approve_pending(port, key, v)
        self.assertEqual(st, 200, after)
        self.assertEqual(after["status"], "paused_by_authority", "D 侧暂停后 E 不得继续派发下一单元")
        self.assertFalse(self.final_file(gid).exists(), "D 侧暂停后 E 偷跑了后续单元")
        states = {u["id"]: u["state"] for u in after["kernel"]["units"]}
        self.assertEqual(states["final"], "pending")
        st, resumed = self.d_command(port, key, "resume")
        self.assertEqual(st, 200, resumed)
        st, cont = self.post(port, key, f"/api/stage-e/workspaces/{gid}/action", {"action": "authority_sync"})
        self.assertEqual(cont["status"], "completed", cont.get("authority"))
        self.assertTrue(self.final_file(gid).is_file())

    def test_d_revision_changes_e_pending_execution(self):
        harness = ProtocolHarness([])
        harness.responder = lambda body: json.dumps({"content": "按 D 权威修订后的约束写出的最终交付"}, ensure_ascii=False)
        harness.__enter__()
        self.addCleanup(harness.__exit__)
        route = harness.route_file(self.root / "route.json", funding="user_authorized_test")
        port, key = self.start_web(route)
        st, v = self.post(port, key, "/api/stage-e/goals", {"text": "写一份需要审批的交付", "dGoalId": self.id,
                                                           "proposal": gated_proposal()})
        self.assertEqual(v["status"], "awaiting_decision", v)
        gid = v["id"]
        meta_path = self.root / "stage-e" / gid / "meta.json"
        meta = json.loads(meta_path.read_text())
        meta["provenance"] = {"origin": "model", "note": "测试中把外部提案标记为模型来源，以验证修订会进入模型重生成"}
        meta_path.write_text(json.dumps(meta, ensure_ascii=False))
        store = channel_tasks.ChannelTasks(self.db)
        root, goal, _ = store.get_task(self.id), None, None
        steps = [dict(s) for s in root["goalContract"]["contract"]["steps"]]
        steps[1]["instruction"] = "根据 A 写说明，并追加约束：结论必须注明适用边界"
        from goal_planner import gc  # noqa: F401
        import goal_runner as gr
        snap = None
        try:
            import goal_contract as gcm
            snap = gcm.plan_snapshot(store, root) if hasattr(gcm, "plan_snapshot") else None
        except Exception:
            snap = None
        if snap is None:
            import goal_planner
            snap = goal_planner.gc.plan_snapshot(store, root)
        store.revise_goal_plan(self.id, steps=steps, expected_snapshot=snap, evidence="用户改口：追加适用边界约束")
        st, after = self.approve_pending(port, key, v)
        self.assertEqual(st, 200, after)
        self.assertEqual(after["status"], "completed", after.get("log"))
        self.assertIn("修订后", self.final_file(gid).read_text("utf-8"))
        self.assertTrue(after["authority"]["revisions"], "E 必须记录 D 权威修订版本引用")
        self.assertEqual(after["authority"]["revisions"][0]["planRevision"], 2)
        self.assertIn("用户改口", json.dumps(after["authority"]["revisions"][0]["evidence"], ensure_ascii=False))
        revise_calls = [r for r in harness.requests
                        if r["body"].get("messages", [{}])[0].get("content", "").startswith("用户通过权威入口")]
        self.assertEqual(len(revise_calls), 1, "修订只应对尚未执行的单元追加一次模型调用")
        apps = json.loads(meta_path.read_text()).get("authorityRevisionApplications")
        self.assertEqual(apps[0]["result"], "revised")


if __name__ == "__main__":
    unittest.main(verbosity=2)
