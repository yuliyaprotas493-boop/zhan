#!/usr/bin/env python3
"""生成式组织的本地执行者与驱动（真实进程，不调用任何模型或付费 API）。

- station_runner：一个临时工位进程。读取编译后的最小上下文，按任务说明
  在自己拥有的路径内真实读写文件，然后报告完成。写入前必须经编排器
  check_write 确认属主，越权写入直接拒绝。
- run_goal：宿主侧驱动。循环激活可运行工位、为每个工位启动一个真实
  子进程、收取结果；依赖满足后自动唤醒等待者。没有常驻调度进程：
  驱动结束即退出，所有子进程在结束前被回收。

任务说明（task spec）是工位职责的可执行部分，由内核/提案方给出：
  {"steps": [{"op": "write", "path": "...", "text": "..."},
             {"op": "concat", "inputs": [...], "path": "..."},
             {"op": "check", "path": "...", "contains": "..."},
             {"op": "sleep", "sec": 1}],
   "artifacts": [{"path": "...", "artifactId": "...", "summary": "..."}],
   "crash": false, "fail": false, "hang": false}
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from .organization import GenerativeOrganization
else:  # 真实子进程直接运行本文件
    from organization import GenerativeOrganization


def _read(workspace, p):
    return (Path(workspace) / p).read_text(encoding="utf-8")


def run_station(state_dir, sid, workspace, task):
    org = GenerativeOrganization(state_dir)
    ctx = org.compile_context(sid)
    log = {"station": sid, "contextBytes": ctx.get("bytes"), "contextDigest": ctx.get("digest"),
           "handoffSeen": [i["handoffId"] for i in ctx.get("items", []) if i["type"] == "handoff"],
           "steps": []}
    if task.get("crash"):
        os._exit(137)  # 模拟执行者异常退出且不报告
    if task.get("hang"):
        while True:
            time.sleep(0.1)
    ok = True
    for step in task.get("steps", []):
        op = step["op"]
        if op in ("write", "concat", "append"):
            chk = org.check_write(sid, step["path"])
            if not chk["ok"]:
                log["steps"].append({"op": op, "path": step["path"], "rejected": chk["reason"]})
                ok = False
                break
            target = Path(workspace) / step["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            if op == "write":
                target.write_text(step.get("text", ""), encoding="utf-8")
            elif op == "append":
                with open(target, "a", encoding="utf-8") as f:
                    f.write(step.get("text", ""))
            else:
                target.write_text("".join(_read(workspace, p) for p in step["inputs"]), encoding="utf-8")
            log["steps"].append({"op": op, "path": step["path"]})
        elif op == "check":
            good = step.get("contains", "") in _read(workspace, step["path"])
            log["steps"].append({"op": op, "path": step["path"], "passed": good})
            org.post(sid, "fact", "检查 " + step["path"] + (" 通过" if good else " 未通过"))
            ok = ok and good
        elif op == "sleep":
            time.sleep(float(step.get("sec", 0.1)))
            org.heartbeat(sid)
        if task.get("fail"):
            ok = False
            break
    result = {"ok": ok, "log": log}
    Path(task["resultPath"]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0 if ok else 1


def spawn(state_dir, sid, workspace, task, result_dir):
    task = {**task, "resultPath": str(Path(result_dir) / (sid + ".result.json"))}
    Path(result_dir).mkdir(parents=True, exist_ok=True)
    tp = Path(result_dir) / (sid + ".task.json")
    tp.write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.Popen([sys.executable, __file__, "station", "--state", str(state_dir),
                             "--station", sid, "--workspace", str(workspace), "--task", str(tp)],
                            start_new_session=True)
    return proc, Path(task["resultPath"])


def run_goal(state_dir, goal_id, workspace, tasks, result_dir, timeout=60, prefer=None):
    """驱动一个目标直到没有可推进的工位。返回真实运行记录。"""
    org = GenerativeOrganization(state_dir)
    Path(result_dir).mkdir(parents=True, exist_ok=True)
    org.set_workspace_root(workspace)
    running = {}
    trace = []
    deadline = time.time() + timeout
    peak_children = 0
    while time.time() < deadline:
        snap = org.snapshot(goal_id)
        for s in snap["stations"]:
            if s["state"] == "proposed" and s["id"] not in running and not s.get("staleIntent"):
                r = org.activate(s["id"], prefer=prefer)
                trace.append({"activate": s["id"], "state": r.get("state"),
                              "waitingFor": r.get("waitingFor")})
        snap = org.snapshot(goal_id)
        by_id = {s["id"]: s for s in snap["stations"]}
        for s in snap["stations"]:
            if s["state"] == "active" and not s.get("pid") and s["id"] not in running:
                task = tasks.get(s["key"])
                if task is None:
                    continue
                proc, rp = spawn(state_dir, s["id"], workspace, task, result_dir)
                org.bind_process(s["id"], proc.pid)
                running[s["id"]] = (proc, rp)
                trace.append({"spawn": s["id"], "pid": proc.pid})
        peak_children = max(peak_children, sum(1 for p, _ in running.values() if p.poll() is None))
        for sid, (proc, rp) in list(running.items()):
            code = proc.poll()
            if code is None:
                continue
            del running[sid]
            st = by_id.get(sid, {})
            if st.get("state") != "active":
                trace.append({"exit": sid, "code": code, "state": st.get("state")})
                continue
            if rp.exists():
                res = json.loads(rp.read_text(encoding="utf-8"))
                task = tasks.get(st["key"], {})
                if res["ok"]:
                    r = org.complete(sid, result="ok", artifacts=task.get("artifacts", []))
                else:
                    r = org.fail(sid, "task-reported-failure")
                trace.append({"exit": sid, "code": code, "report": r.get("state"),
                              "contextBytes": res["log"]["contextBytes"],
                              "handoffSeen": res["log"]["handoffSeen"]})
            else:
                org.reap(force_dead=True)
                trace.append({"exit": sid, "code": code, "report": "no-report"})
        snap = org.snapshot(goal_id)
        states = [s["state"] for s in snap["stations"]]
        if running or "active" in states or "proposed" in states:
            time.sleep(0.05)
            continue
        break
    for sid, (proc, _) in running.items():
        proc.kill()
    snap = org.snapshot(goal_id)
    return {"trace": trace, "peakChildren": peak_children, "snapshot": snap,
            "leftoverChildren": sum(1 for p, _ in running.values() if p.poll() is None)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("station")
    s.add_argument("--state", required=True)
    s.add_argument("--station", required=True)
    s.add_argument("--workspace", required=True)
    s.add_argument("--task", required=True)
    p = sub.add_parser("snapshot")
    p.add_argument("--state", required=True)
    p.add_argument("--goal")
    a = ap.parse_args(argv)
    if a.cmd == "station":
        task = json.loads(Path(a.task).read_text(encoding="utf-8"))
        return run_station(a.state, a.station, a.workspace, task)
    print(json.dumps(GenerativeOrganization(a.state).snapshot(a.goal), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
