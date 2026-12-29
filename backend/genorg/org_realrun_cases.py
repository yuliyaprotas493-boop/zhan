"""生成式组织真实运行测试：真实子进程、属主锁、崩溃接力、扩缩容、撤销/租约回收、资源选择与重启持久化。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
from .test_org_support import Base, ENVELOPE, RESOURCES
from .organization import GenerativeOrganization, pid_alive
from .runner import run_goal, spawn


class RealRunTests(Base):
    def pipeline(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        r = self.org.apply_proposal("g1", {"proposalId": "p1", "rationale": "两路取材后合并并独立核验",
            "stations": [
                {"key": "取材甲", "authoritySeat": "bing.1", "actions": ["research"], "owns": ["work/a.txt"],
                 "capabilities": ["python"], "deliverable": "a.txt"},
                {"key": "取材乙", "authoritySeat": "bing.1", "actions": ["research"], "owns": ["work/b.txt"],
                 "capabilities": ["python"], "deliverable": "b.txt"},
                {"key": "合并", "authoritySeat": "gong.1", "actions": ["build"], "owns": ["work/merged.txt"],
                 "capabilities": ["python"], "deliverable": "merged.txt"},
                {"key": "核验", "authoritySeat": "xing.1", "actions": ["verify"], "reviewOf": "合并",
                 "owns": ["work/verify.md"], "capabilities": ["python"]},
            ],
            "relations": [{"from": "合并", "to": "取材甲", "kind": "depends_on"},
                          {"from": "合并", "to": "取材乙", "kind": "depends_on"},
                          {"from": "核验", "to": "合并", "kind": "depends_on"},
                          {"from": "核验", "to": "合并", "kind": "reviews"}]})
        self.assertTrue(r["ok"], r)
        return {
            "取材甲": {"steps": [{"op": "write", "path": "work/a.txt", "text": "甲资料\n"}],
                       "artifacts": [{"path": "work/a.txt", "artifactId": "mat-a", "summary": "甲资料"}]},
            "取材乙": {"steps": [{"op": "write", "path": "work/b.txt", "text": "乙资料\n"}],
                       "artifacts": [{"path": "work/b.txt", "artifactId": "mat-b", "summary": "乙资料"}]},
            "合并": {"steps": [{"op": "concat", "inputs": ["work/a.txt", "work/b.txt"], "path": "work/merged.txt"}],
                     "artifacts": [{"path": "work/merged.txt", "artifactId": "merged", "summary": "合并稿"}]},
            "核验": {"steps": [{"op": "check", "path": "work/merged.txt", "contains": "乙资料"},
                               {"op": "write", "path": "work/verify.md", "text": "核验通过\n"}],
                     "artifacts": [{"path": "work/verify.md", "artifactId": "verify", "summary": "核验记录"}]},
        }

    def test_multi_station_collaboration_real_processes(self):
        tasks = self.pipeline()
        out = run_goal(self.state, "g1", self.ws, tasks, self.results)
        self.assertEqual(self.states(), {"取材甲": "done", "取材乙": "done", "合并": "done", "核验": "done"})
        self.assertEqual((self.ws / "work/merged.txt").read_text(), "甲资料\n乙资料\n")
        self.assertTrue((self.ws / "work/verify.md").exists())
        spawned = [t for t in out["trace"] if "spawn" in t]
        self.assertEqual(len(spawned), 4)
        self.assertEqual(len({t["pid"] for t in spawned}), 4)
        self.assertGreaterEqual(out["peakChildren"], 2)  # 两路取材真实并行
        self.assertEqual(out["leftoverChildren"], 0)
        snap = out["snapshot"]
        self.assertEqual(snap["resources"]["liveStations"], 0)
        self.assertEqual(snap["resources"]["liveProcesses"], 0)
        for t in spawned:
            self.assertFalse(pid_alive(t["pid"]), "子进程应已回收")
        # 合并工位的最小上下文包含两个依赖产物
        ids = self.ids()
        # 资源选择：本地确定性能力优先于模型
        for s in snap["stations"]:
            self.assertEqual(s["resource"]["id"], "local-py")
        merged_exit = [t for t in out["trace"] if t.get("exit") == ids["合并"]][0]
        self.assertLessEqual(merged_exit["contextBytes"], 3072)
        # 完成后属主释放：新工位可接管同一路径
        r = self.org.apply_proposal("g1", {"stations": [
            {"key": "修订", "authoritySeat": "gong.1", "actions": ["build"], "owns": ["work/merged.txt"]}]})
        self.assertTrue(r["ok"], r)
        print("\n[pipeline] peak children =", out["peakChildren"], "spawned =", len(spawned))

    def test_handoff_relay_after_crash_then_resume_in_new_session(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "写作", "authoritySeat": "gong.1", "actions": ["build"], "owns": ["work/draft"],
             "capabilities": ["python"]},
            {"key": "发布准备", "authoritySeat": "gong.1", "actions": ["build"], "owns": ["work/final.txt"],
             "capabilities": ["python"]}],
            "relations": [{"from": "发布准备", "to": "写作", "kind": "depends_on"}]})
        ids = self.ids()
        # 写作工位先完成一部分，然后进程崩溃且不报告
        self.org.activate(ids["写作"])
        proc, rp = spawn(self.state, ids["写作"], self.ws, {"steps": [
            {"op": "write", "path": "work/draft/part1.txt", "text": "第一段\n"}, {"op": "sleep", "sec": 0.3}]},
            self.results)
        self.org.bind_process(ids["写作"], proc.pid)
        proc.wait()
        self.assertTrue(rp.exists())
        # 模拟：之后该工位的执行者崩溃（真实 kill）
        self.org.activate(ids["写作"]) if self.states()["写作"] == "proposed" else None
        hung, _ = spawn(self.state, ids["写作"], self.ws, {"hang": True}, self.results)
        self.org.bind_process(ids["写作"], hung.pid)
        hung.kill()
        hung.wait()
        self.org.reap(force_dead=True)
        self.assertEqual(self.states()["写作"], "needs_reconcile")
        # 结果不明：属主锁保留，别的工位不能抢占；不自动重放
        clash = self.org.apply_proposal("g1", {"stations": [
            {"key": "抢占", "authoritySeat": "gong.1", "actions": ["build"], "owns": ["work/draft"]}]})
        self.assertEqual(clash["reason"], "file-owner-clash")
        # 下游仍在等待
        run_goal(self.state, "g1", self.ws, {}, self.results, timeout=2)
        self.assertEqual(self.states()["发布准备"], "waiting")
        # 建立接替工位并接力
        r = self.org.apply_proposal("g1", {"stations": [
            {"key": "写作接替", "authoritySeat": "gong.1", "actions": ["build"], "capabilities": ["python"]}]})
        succ = r["stations"]["写作接替"]
        h = self.org.offer_handoff(ids["写作"], succ, {"completed": [{"path": "work/draft/part1.txt"}],
                                                     "remaining": ["写第二段"],
                                                     "unknownCalls": ["call-77-result-unknown"],
                                                     "notes": "前工位崩溃，第一段已落盘"})
        self.assertTrue(h["ok"], h)
        # 非指定接替者不能接手
        self.assertEqual(self.org.accept_handoff(h["handoffId"], ids["发布准备"])["reason"],
                         "handoff-acceptor-mismatch")
        acc = self.org.accept_handoff(h["handoffId"], succ)
        self.assertTrue(acc["ok"], acc)
        self.assertEqual(acc["owns"], ["work/draft"])
        self.assertEqual(acc["unknownCalls"], ["call-77-result-unknown"])
        self.assertEqual(self.states()["写作"], "handed_off")
        # 新会话接手：重新打开编排器对象（模拟宿主重启），继续驱动
        fresh = GenerativeOrganization(self.state)
        self.assertEqual({s["key"]: s["state"] for s in fresh.snapshot("g1")["stations"]}["写作接替"], "proposed")
        tasks = {"写作接替": {"steps": [{"op": "write", "path": "work/draft/part2.txt", "text": "第二段\n"}],
                              "artifacts": [{"path": "work/draft/part2.txt", "artifactId": "part2"}]},
                 "发布准备": {"steps": [{"op": "concat", "inputs": ["work/draft/part1.txt", "work/draft/part2.txt"],
                                        "path": "work/final.txt"}],
                              "artifacts": [{"path": "work/final.txt", "artifactId": "final"}]}}
        out = run_goal(self.state, "g1", self.ws, tasks, self.results)
        st = self.states()
        self.assertEqual(st["写作接替"], "done", out["trace"])
        self.assertEqual(st["发布准备"], "done", out["trace"])
        self.assertEqual((self.ws / "work/final.txt").read_text(), "第一段\n第二段\n")
        succ_exit = [t for t in out["trace"] if t.get("exit") == succ][0]
        self.assertEqual(succ_exit["handoffSeen"], [h["handoffId"]])  # 接替者真实读到交接包

    def test_scale_up_down_and_capacity(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.configure(limits={"maxConcurrentStations": 2})
        self.org.apply_proposal("g1", {"stations": [
            {"key": "w1", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/w1"],
             "capabilities": ["python"]}]})
        up = self.org.resize("g1", add=[
            {"key": "w2", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/w2"], "capabilities": ["python"]},
            {"key": "w3", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/w3"], "capabilities": ["python"]}],
            reason="发现可并行的独立工作")
        self.assertTrue(up["ok"], up)
        ids = self.ids()
        tasks = {k: {"steps": [{"op": "sleep", "sec": 1.0}, {"op": "write", "path": f"work/{k}/o.txt", "text": k}],
                     "artifacts": [f"work/{k}/o.txt"]} for k in ("w1", "w2", "w3")}
        out = run_goal(self.state, "g1", self.ws, tasks, self.results)
        self.assertLessEqual(out["peakChildren"], 2)  # 容量槽限制真实生效
        st = self.states()
        # 容量释放后等待者被自动唤醒并完成：三者都完成，但峰值并发不超过 2
        self.assertEqual(set(st.values()), {"done"}, out["trace"])
        waits = [t for t in out["trace"] if t.get("state") == "waiting"]
        self.assertTrue(waits, out["trace"])  # 至少一次因容量槽已满而等待
        for k in ("w1", "w2", "w3"):
            self.assertEqual((self.ws / f"work/{k}/o.txt").read_text(), k)
        # 缩容：撤销尚未运行的工位
        self.org.resize("g1", add=[{"key": "w4", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/w4"]}])
        ids = self.ids()
        down = self.org.resize("g1", remove=[ids["w4"]], reason="不再需要")
        self.assertTrue(down["ok"], down)
        self.assertEqual(self.states()["w4"], "revoked")
        print("\n[scale] peak children under cap 2 =", out["peakChildren"])

    def test_revoke_kills_real_process_and_releases_locks(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "long", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/long"],
             "capabilities": ["python"]}]})
        sid = self.ids()["long"]
        self.org.activate(sid)
        proc, _ = spawn(self.state, sid, self.ws, {"hang": True}, self.results)
        self.org.bind_process(sid, proc.pid)
        self.assertTrue(pid_alive(proc.pid))
        r = self.org.retire(sid, "revoked", "用户撤销")
        proc.wait(timeout=5)
        self.assertTrue(r["processStopped"])
        self.assertFalse(pid_alive(proc.pid))
        again = self.org.apply_proposal("g1", {"stations": [
            {"key": "next", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/long"]}]})
        self.assertTrue(again["ok"], again)

    def test_lease_expiry_and_dissolve_leave_no_processes(self):
        clock = [time.time()]
        org = GenerativeOrganization(self.state, clock=lambda: clock[0])
        org.open_goal("g1", 1, ENVELOPE)
        org.configure(limits={"leaseTtlSec": 10})
        org.apply_proposal("g1", {"stations": [
            {"key": "stale", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/s"], "capabilities": ["python"]},
            {"key": "idle", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/i"]}]})
        ids = {s["key"]: s["id"] for s in org.snapshot("g1")["stations"]}
        org.activate(ids["stale"])
        proc, _ = spawn(self.state, ids["stale"], self.ws, {"hang": True}, self.results)
        org.bind_process(ids["stale"], proc.pid)
        clock[0] += 11
        org.reap()
        proc.wait(timeout=5)
        st = {s["key"]: s["state"] for s in org.snapshot("g1")["stations"]}
        self.assertEqual(st["stale"], "expired")
        self.assertFalse(pid_alive(proc.pid))
        d = org.dissolve("g1")
        self.assertEqual(d["retired"], [ids["idle"]])
        snap = org.snapshot("g1")
        self.assertEqual(snap["resources"]["liveStations"], 0)
        self.assertEqual(snap["resources"]["liveProcesses"], 0)

    def test_write_outside_ownership_is_rejected_by_real_runner(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "owner", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/own"], "capabilities": ["python"]},
            {"key": "other", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/other"], "capabilities": ["python"]}]})
        tasks = {"owner": {"steps": [{"op": "write", "path": "work/other/x.txt", "text": "越权"}]},
                 "other": {"steps": [{"op": "write", "path": "work/other/x.txt", "text": "本主"}]}}
        run_goal(self.state, "g1", self.ws, tasks, self.results)
        self.assertEqual(self.states()["owner"], "failed")
        self.assertEqual((self.ws / "work/other/x.txt").read_text(), "本主")

    def test_resource_selection_respects_paid_quota_memory(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "m", "authoritySeat": "bing.1", "actions": ["implement"], "capabilities": ["review"], "memoryMb": 100},
            {"key": "big", "authoritySeat": "bing.1", "actions": ["implement"], "capabilities": ["python"], "memoryMb": 5000},
            {"key": "big2", "authoritySeat": "bing.1", "actions": ["implement"], "capabilities": ["python"], "memoryMb": 3000}]})
        ids = self.ids()
        r = self.org.activate(ids["m"])  # local-py 没有 review 能力；paid 不允许 → free-model
        self.assertEqual(r["resource"]["id"], "free-model", r)
        self.org.configure(blocked_pools=["free-pool"])
        # 内存预算：8GB 单机预算 6144 内，两个大工位不能同时占
        self.org.complete  # noqa
        a = self.org.activate(ids["big"])
        self.assertEqual(a["state"], "active", a)
        b = self.org.activate(ids["big2"])
        self.assertEqual(b["state"], "waiting")
        self.assertEqual(b.get("reason") or b.get("waitingFor"), "memory-budget-exceeded", b)

    def test_quota_blocked_route_is_skipped(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.configure(blocked_pools=["free-pool"])
        self.org.apply_proposal("g1", {"stations": [
            {"key": "m", "authoritySeat": "bing.1", "actions": ["implement"], "capabilities": ["review"]}]})
        r = self.org.activate(self.ids()["m"])
        self.assertEqual(r["state"], "waiting")
        self.assertEqual(r["reason"], "no-authorized-resource")
        self.assertIn({"id": "paid-model", "reason": "paid-not-allowed"}, r["rejected"])
        self.assertIn({"id": "free-model", "reason": "quota-blocked"}, r["rejected"])

    def test_context_is_minimal_scoped_and_secret_free(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "a", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/a"]},
            {"key": "b", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/b"]}]})
        ids = self.ids()
        self.org.activate(ids["a"])
        self.org.activate(ids["b"])
        self.assertEqual(self.org.post(ids["a"], "fact", "token sk-" + "A" * 24)["reason"],
                         "board-contains-secret-shape")
        self.org.post(ids["a"], "fact", "只给 b 的事实", audience=["b"])
        self.org.post(ids["a"], "progress", "只给别人的进度", audience=["zzz"])
        for i in range(40):
            self.org.post(ids["a"], "progress", f"进度 {i} " + "填充" * 60)
        ctx = self.org.compile_context(ids["b"])
        self.assertLessEqual(ctx["bytes"], 3072)
        texts = [i.get("text") for i in ctx["items"]]
        self.assertNotIn("只给别人的进度", texts)
        self.assertGreater(ctx["omitted"], 0)
        ctx_a = self.org.compile_context(ids["a"])
        self.assertNotIn("只给 b 的事实", [i.get("text") for i in ctx_a["items"]])

    def test_intent_generation_change_marks_stale(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "a", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/a"]}]})
        sid = self.ids()["a"]
        self.assertEqual(self.org.apply_proposal("g1", {"intentGeneration": 0, "stations": []})["reason"],
                         "stale-intent-generation")
        self.org.open_goal("g1", 2, ENVELOPE)
        self.assertEqual(self.org.activate(sid)["reason"], "station-from-stale-intent")

    def test_state_survives_process_restart_and_events_append(self):
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            {"key": "a", "authoritySeat": "bing.1", "actions": ["implement"], "owns": ["work/a"]}]})
        out = subprocess.run([sys.executable, str(HERE / "runner.py"), "snapshot", "--state", str(self.state)],
                             capture_output=True, text=True, check=True)
        snap = json.loads(out.stdout)
        self.assertEqual(snap["stations"][0]["key"], "a")
        events = [json.loads(l) for l in (self.state / "organization-events.jsonl").read_text().splitlines()]
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))


