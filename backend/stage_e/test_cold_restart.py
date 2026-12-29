"""Stage E Round 2 · 真实跨 OS 进程杀停重启冷接手 + needs_reconcile 人工核对 HTTP 实测。

流程（真实 goal_web 子进程，真实 SIGTERM）：
1. 启动 goal_web（PID A），提交含一个慢单元的外部结构提案；第一波完成后慢单元处于 running；
2. SIGTERM 杀死 PID A，确认进程已退出；
3. 启动全新 goal_web（PID B，空白内存，只给同一磁盘 dataDir）：启动恢复把 running 单元标为 unknown，
   工作区进入 needs_reconcile，慢单元不被重放；
4. 未经核对不能继续；POST /api/stage-e/workspaces/<id>/reconcile 人工核对为 done（附依据）→ 审计日志落盘，
   继续跑完剩余单元并独立核验；已完成单元 attempts 不变（没有重做）。
运行：PYTHONPATH=backend python3 -m unittest stage_e.test_cold_restart -v
"""
from __future__ import annotations

import json
from http.client import RemoteDisconnected
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from stage_e.planner import local_planner
from stage_e.test_goal_web_mount import REPO, free_port


def slow_proposal(gid_placeholder="g"):
    p = local_planner("整理本周工作清单", gid_placeholder)
    return p


class ColdRestart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.data.mkdir()
        self.config = root / "goals.json"
        self.config.write_text(json.dumps(dict(version=1, db=str(root / "db.sqlite"), dataDir=str(self.data), goals=[])))

    def tearDown(self):
        for p in getattr(self, "procs", []):
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
        self.tmp.cleanup()

    def start(self):
        port = free_port()
        p = subprocess.Popen([sys.executable, str(REPO / "backend/orca/goal_web.py"), str(self.config), "--port", str(port)],
                             cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.procs = getattr(self, "procs", []) + [p]
        base = "http://127.0.0.1:%d" % port
        for _ in range(150):
            try:
                urllib.request.urlopen(base + "/api/stage-e/health", timeout=1).read()
                break
            except Exception:
                if p.poll() is not None:
                    raise RuntimeError(p.stdout.read())
                time.sleep(0.1)
        return p, base, (self.data / ".goal-web-key").read_text().strip()

    def call(self, base, key, method, path, body=None):
        headers = {"Authorization": "Bearer " + key}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers.update({"Content-Type": "application/json", "Origin": base})
        req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw.decode())
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw.decode()

    def test_sigterm_restart_unknown_reconcile_and_continue(self):
        a, base_a, key = self.start()
        pid_a = a.pid
        # 用本地规划器的结构作为外部提案，把其中一个中间单元换成慢命令，便于在执行中杀进程
        planned = local_planner("实现一个脚本并测试，然后独立复核", "__GOALID__")
        proposal = planned["proposal"]
        proposal["stations"] = planned["stations"]
        units = proposal["units"]
        slow = next(u for u in units if u["id"] not in ("intake",) and not u.get("reviews") and (u.get("run") or {}).get("capabilityId") == "cmd.python3"
                   and any(slow_id_dep for x in units for slow_id_dep in [u["id"] in x.get("dependsOn", [])]))
        run = slow["run"]
        code = run["input"]["args"][-1]
        run["input"]["args"][-1] = code + "\nimport time\ntime.sleep(25)\n"  # 先真实产出，再停留，模拟“已产出但回执未落账”时被杀
        run["timeoutMs"] = 60000
        import threading
        result = {}

        def submit():
            try:
                result["r"] = self.call(base_a, key, "POST", "/api/stage-e/goals",
                                        {"text": "实现一个脚本并测试，然后独立复核", "proposal": proposal})
            except (RemoteDisconnected, ConnectionResetError):
                result["disconnected"] = True
        th = threading.Thread(target=submit)
        th.start()
        # 等待慢单元进入 running（meta.json 中 kernelState）
        gid = None
        deadline = time.time() + 30
        while time.time() < deadline and gid is None:
            for d in (self.data / "stage-e").glob("g-*"):
                ks = d / "kernel-state.json"
                if ks.is_file():
                    st = json.loads(ks.read_text())
                    if any(u["id"] == slow["id"] and u["status"] == "running" for u in st.get("units", [])):
                        gid = d.name
            time.sleep(0.2)
        self.assertIsNotNone(gid, "慢单元应进入 running")
        gdir = self.data / "stage-e" / gid
        before = json.loads((gdir / "meta.json").read_text())
        done_before = sorted(u["id"] for u in json.loads((gdir / "kernel-state.json").read_text())["units"] if u["status"] == "done")
        attempts_before = dict(before["attempts"])
        self.assertTrue(done_before, "第一波应已完成")

        os.kill(pid_a, signal.SIGTERM)
        rc = a.wait(timeout=15)
        th.join(timeout=10)
        self.assertFalse(th.is_alive())
        self.assertTrue(result.get("disconnected"), result)
        self.assertIsNotNone(a.poll(), "PID A 应已退出")

        b, base_b, key_b = self.start()
        pid_b = b.pid
        self.assertNotEqual(pid_a, pid_b)
        st, view = self.call(base_b, key_b, "GET", "/api/stage-e/workspaces/" + gid)
        self.assertEqual(st, 200)
        states = {u["id"]: u["state"] for u in view["kernel"]["units"]}
        self.assertEqual(view["status"], "needs_reconcile", states)
        self.assertEqual(states[slow["id"]], "unknown")
        meta_b = json.loads((gdir / "meta.json").read_text())
        self.assertEqual(meta_b["attempts"].get(slow["id"]), attempts_before.get(slow["id"]), "unknown 单元不得被重放")
        for u in done_before:
            self.assertEqual(states[u], "done")
            self.assertEqual(meta_b["attempts"].get(u), attempts_before.get(u), "已完成单元不得重做")
        self.assertTrue(any(s.get("event") == "restart-recovery" for s in meta_b["sessions"]))

        # 缺少依据被拒
        st, err = self.call(base_b, key_b, "POST", "/api/stage-e/workspaces/%s/reconcile" % gid,
                            {"unitId": slow["id"], "outcome": "done", "evidence": ""})
        self.assertEqual(st, 409)
        # 慢进程已被杀，核对磁盘产物判定实际结果
        admitted = next(u for u in before["proposal"]["units"] if u["id"] == slow["id"])
        outputs = admitted["run"]["outputs"]
        self.assertTrue(all(o.startswith(f"work/{gid}/") for o in outputs))
        produced = all((gdir / "files" / o).is_file() for o in outputs) if outputs else False
        self.assertTrue(produced, "慢单元被杀前应已落盘产物")
        outcome = "done"
        st, rv = self.call(base_b, key_b, "POST", "/api/stage-e/workspaces/%s/reconcile" % gid,
                           {"unitId": slow["id"], "outcome": outcome,
                            "evidence": "重启后核对磁盘产物 %s：%s" % (outputs, "齐全" if produced else "缺失")})
        self.assertEqual(st, 200, rv)
        self.assertFalse(rv["reconciliation"]["reconciledUnitRerun"])
        audit = (gdir / "reconcile-audit.jsonl").read_text()
        self.assertIn(slow["id"], audit)
        final = {u["id"]: u["state"] for u in rv["kernel"]["units"]}
        meta_f = json.loads((gdir / "meta.json").read_text())
        for u in done_before:
            self.assertEqual(meta_f["attempts"].get(u), attempts_before.get(u))
        st, ver = self.call(base_b, key_b, "GET", "/api/stage-e/workspaces/%s/verify" % gid)
        self.assertEqual(st, 200)
        self.assertEqual(ver["verdict"], "PENDING")
        st, ver = self.call(base_b, key_b, "POST", "/api/stage-e/workspaces/%s/verify" % gid, {})
        self.assertEqual(st, 200)
        self.assertTrue(ver["integrity_passed"], ver.get("failing"))
        self.assertTrue(ver["task_passed"], ver["taskVerdict"])
        self.assertEqual(rv["status"], "completed", final)
        self.assertEqual(meta_f["attempts"].get(slow["id"]), attempts_before.get(slow["id"]))
        print(json.dumps({"pidA": pid_a, "sigtermExit": rc, "pidB": pid_b, "doneBeforeKill": done_before,
                          "slowUnit": slow["id"], "slowOutputsProduced": produced, "reconciledAs": outcome,
                          "statusAfterReconcile": rv["status"], "finalStates": final,
                          "attemptsBefore": attempts_before, "attemptsAfter": meta_f["attempts"],
                          "verifyVerdict": ver.get("verdict"), "sessions": meta_f["sessions"]}, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
