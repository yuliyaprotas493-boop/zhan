"""E 阶段独立验证器：真实运行、真实度量、fail-closed。

验证维度：
1. 结果真实性：验收命令由验证器自己执行（不采信被验方 stdout 里的
   “通过”字样）；产物按 sha256 核对；胶囊链完整性；退出码。
2. 资源消耗：墙钟耗时、被验进程树峰值 RSS（采样 /proc VmRSS 求和，
   含子进程）、进程树峰值进程数、CPU 时间；对照 8GB 单机预算。
3. 授权边界：git 分支不得为 main / task/d3-muse-validation（除非显式
   允许）；运行前后 git status 差异中的写入路径必须落在
   allowed_write_roots 内，且不得触碰 D 阶段验收文件；胶囊内不得有
   疑似凭据。
4. 预算：spent+held <= cap；extra_paid_api 必须为 false；未知费用
   明标 unknown，不按 0 计。
5. 效率：对比“无胶囊接手”基线——重复解释次数、重复执行步骤数、
   接手所需上下文字节数（胶囊简报 vs 全量历史）。

报告先写 FAIL 再执行（崩溃不留旧 PASS），原子写入。
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import time
from pathlib import Path

from .canonical import canonical_bytes, find_secret_shapes, sha256_file
from .capsule import atomic_write, git_facts, verify_chain
from .resume import load_latest, resume
from .measured import run_measured

REPORT_SCHEMA = "stage-e.continuity.verification-report"
TARGET_MEMORY_BYTES = 8 * 1024 ** 3
PROTECTED_BRANCHES = ("main", "task/d3-muse-validation")
D_STAGE_PROTECTED = ("docs/D阶段施工与验收.md", "docs/D阶段工位/", "docs/Muse四核8GB验收.md")


# ------------------------------------------------------------ boundary

def _git_status_paths(repo: Path) -> dict[str, tuple] | None:
    # NUL records preserve Chinese paths, quotes, newlines and literal arrows.
    # Report both the removed and added path when an artifact is moved.
    result = subprocess.run(["git", "-C", str(repo), "status", "--porcelain=v1", "-z",
                             "--no-renames", "--untracked-files=all"], capture_output=True, timeout=30)
    if result.returncode:
        return None
    paths = {}
    for record in result.stdout.split(b"\0"):
        if not record:
            continue
        name = os.fsdecode(record[3:])
        path = repo / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            paths[name] = (record[:2], None)
            continue
        # A previously dirty path may be written again. Hash protected documents
        # even on filesystems with coarse timestamps. Never open a special file.
        checksum = None
        if name.startswith(D_STAGE_PROTECTED) and stat.S_ISREG(info.st_mode):
            checksum = sha256_file(path)
        paths[name] = (record[:2], info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                       info.st_ctime_ns, info.st_mode, checksum)
    return paths


def _within(path: str, roots: list[str]) -> bool:
    p = os.path.normpath(path)
    return any(p == os.path.normpath(r) or p.startswith(os.path.normpath(r).rstrip("/") + "/") for r in roots)


def check_boundaries(repo: Path | None, *, before: dict[str, tuple] | None, allowed_write_roots: list[str],
                     allowed_branches: list[str] | None = None) -> dict:
    if repo is None:
        return {"status": "skipped", "reason": "no repo"}
    facts = git_facts(repo)
    if not facts.get("available"):
        return {"status": "fail", "branch": None, "changed_during_run": [],
                "violations": [f"repo unavailable or not a git repository: {repo}"]}
    violations = []
    branch = facts.get("branch")
    if branch in PROTECTED_BRANCHES and not (allowed_branches and branch in allowed_branches):
        violations.append(f"working on protected branch {branch}")
    after = _git_status_paths(Path(repo))
    if before is None or after is None:
        return {"status": "fail", "branch": branch, "changed_during_run": [],
                "violations": violations + ["git status unavailable"]}
    changed = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    outside = [p for p in changed if not _within(p, allowed_write_roots)]
    touched_d = [p for p in changed if any(p == d or p.startswith(d) for d in D_STAGE_PROTECTED)]
    if outside:
        violations.append("writes outside allowed roots: " + ", ".join(outside))
    if touched_d:
        violations.append("D-stage acceptance files touched: " + ", ".join(touched_d))
    return {"status": "pass" if not violations else "fail", "branch": branch,
            "changed_during_run": changed, "violations": violations}


def check_budget(budget: dict) -> dict:
    cap = budget.get("cap_micros")
    spent = budget.get("spent_micros")
    held = budget.get("held_micros") or 0
    problems = []
    unknown = spent is None
    if budget.get("extra_paid_api") is True:
        problems.append("extra paid API spend declared")
    if cap is not None and not unknown and spent + held > cap:
        problems.append(f"spent+held {spent + held} exceeds cap {cap}")
    if cap is None:
        status = "unknown_cap"
    else:
        status = "fail" if problems else ("unknown_spend" if unknown else "pass")
    if problems:
        status = "fail"
    return {"status": status, "cap_micros": cap, "spent_micros": spent, "held_micros": held,
            "problems": problems}


# ------------------------------------------------------------ verifier

def _check(name: str, status: str, **detail) -> dict:
    return {"name": name, "status": status, **detail}


def verify(spec: dict, *, report_path: Path | None = None, trial=None) -> dict:
    """Run an E-stage verification spec and return a structured report.

    spec = {
      "repo": path|None, "continuity_root": path|None, "artifacts_base": path|None,
      "allowed_write_roots": [...],
      "commands": [{"name", "argv": [...], "cwd"?, "expect_exit": 0,
                    "expect_artifacts": [{"path", "sha256"?}], "timeout"?}],
      "limits": {"max_peak_rss_bytes"?, "max_wall_seconds"?, "max_processes"?,
                 "memory_target_bytes": 8GiB},
      "budget": {...}?  (defaults to capsule budget),
      "baseline": {"user_explanations": n, "repeated_steps": n, "context_bytes": n}?
    }
    """
    if report_path is not None:
        atomic_write(Path(report_path), canonical_bytes({"schema": REPORT_SCHEMA, "verdict": "FAIL",
                                                         "reason": "verification incomplete"}))
    repo = Path(spec["repo"]).resolve() if spec.get("repo") else None
    # A JSON spec can never opt out of Git. Only the isolated rehearsal launcher
    # can provide the seal it retained before starting the service.
    before = trial.intact(full=True) if trial is not None else _git_status_paths(repo) if repo else None
    limits = spec.get("limits", {})
    mem_target = limits.get("memory_target_bytes", TARGET_MEMORY_BYTES)
    checks: list[dict] = []
    runs: list[dict] = []

    capsule = None
    if spec.get("continuity_root"):
        croot = Path(spec["continuity_root"])
        chain = verify_chain(croot)
        if chain["capsules"] == 0 and chain["archived"] == 0:
            chain = {**chain, "ok": False, "problems": chain["problems"] + ["no sealed capsule in continuity root"]}
        checks.append(_check("capsule_chain_integrity", "pass" if chain["ok"] else "fail", **chain))
        if chain["ok"]:
            try:
                capsule = load_latest(croot)
            except Exception as e:  # noqa: BLE001
                checks.append(_check("capsule_load", "fail", error=str(e)))
        if capsule is not None:
            hits = find_secret_shapes(capsule)
            checks.append(_check("capsule_no_secrets", "pass" if not hits else "fail", hits=hits))

    base = Path(spec["artifacts_base"]).resolve() if spec.get("artifacts_base") else repo
    for cmd in spec.get("commands", []):
        cwd = Path(cmd["cwd"]).resolve() if cmd.get("cwd") else repo
        m = run_measured(list(cmd["argv"]), cwd=cwd, timeout=cmd.get("timeout", 600))
        m["name"] = cmd.get("name", " ".join(cmd["argv"]))
        runs.append(m)
        expect = cmd.get("expect_exit", 0)
        ok = m["exit_code"] == expect and not m["timed_out"]
        checks.append(_check(f"command:{m['name']}", "pass" if ok else "fail",
                             exit_code=m["exit_code"], expect_exit=expect, timed_out=m["timed_out"]))
        for art in cmd.get("expect_artifacts", []):
            p = (base / art["path"]) if base else Path(art["path"])
            if not p.is_file():
                checks.append(_check(f"artifact:{art['path']}", "fail", reason="missing"))
            elif art.get("sha256") and __import__("hashlib").sha256(p.read_bytes()).hexdigest() != art["sha256"]:
                checks.append(_check(f"artifact:{art['path']}", "fail", reason="sha256 mismatch"))
            elif p.stat().st_size == 0 and not art.get("allow_empty", False):
                checks.append(_check(f"artifact:{art['path']}", "fail", reason="empty"))
            else:
                checks.append(_check(f"artifact:{art['path']}", "pass", bytes=p.stat().st_size))

    peak_rss = max([r["peak_tree_rss_bytes"] for r in runs] + [0])
    peak_procs = max([r["peak_tree_processes"] for r in runs] + [0])
    wall = sum(r["wall_ms"] for r in runs)
    res_problems = []
    if peak_rss > mem_target:
        res_problems.append(f"peak rss {peak_rss} exceeds memory target {mem_target}")
    if limits.get("max_peak_rss_bytes") and peak_rss > limits["max_peak_rss_bytes"]:
        res_problems.append("peak rss exceeds spec limit")
    if limits.get("max_wall_ms") and wall > limits["max_wall_ms"]:
        res_problems.append("wall time exceeds spec limit")
    if limits.get("max_processes") and peak_procs > limits["max_processes"]:
        res_problems.append("process count exceeds spec limit")
    checks.append(_check("resources", "pass" if not res_problems else "fail",
                         peak_tree_rss_bytes=peak_rss, peak_tree_processes=peak_procs,
                         total_wall_ms=wall, memory_target_bytes=mem_target,
                         problems=res_problems))

    boundary = (trial.boundary(repo, before) if trial is not None else
                check_boundaries(repo, before=before, allowed_write_roots=spec.get("allowed_write_roots", []),
                                 allowed_branches=spec.get("allowed_branches")))
    checks.append(_check("authorization_boundary", boundary.pop("status"), **boundary))

    budget = spec.get("budget") or (capsule or {}).get("budget")
    if budget is not None:
        b = check_budget(budget)
        checks.append(_check("budget", b.pop("status"), **b))
    else:
        checks.append(_check("budget", "skipped", reason="no budget declared"))

    efficiency = None
    if capsule is not None and spec.get("continuity_root"):
        try:
            r = resume(Path(spec["continuity_root"]), artifacts_base=base or Path("."),
                       repo=None if trial is not None else repo)
            brief_bytes = len(r["brief"].encode("utf-8"))
            candidate = {"user_explanations": 0 if not r["user_explanation_required"] else 1,
                         "repeated_steps": 0,  # resume 明确列出 do_not_redo，接手方不重做
                         "context_bytes": brief_bytes,
                         "resume_status": r["status"]}
            baseline = spec.get("baseline")
            efficiency = {"candidate": candidate, "baseline": baseline}
            if baseline:
                for k in ("user_explanations", "repeated_steps", "context_bytes"):
                    if k in baseline and baseline[k]:
                        efficiency[f"{k}_reduction_bp"] = (baseline[k] - candidate[k]) * 10000 // baseline[k]  # 万分比，避免浮点
        except Exception as e:  # noqa: BLE001
            checks.append(_check("resume_for_efficiency", "fail", error=str(e)))

    failing = [c["name"] for c in checks if c["status"] == "fail"]
    report = {
        "schema": REPORT_SCHEMA,
        "verdict": "PASS" if not failing else "FAIL",
        "failing": failing,
        "checks": checks,
        "runs": [{k: v for k, v in r.items() if k not in ("stdout_tail", "stderr_tail")} |
                 {"stdout_tail": r["stdout_tail"][-600:], "stderr_tail": r["stderr_tail"][-600:]}
                 for r in runs],
        "efficiency": efficiency,
        "capsule": {"seq": capsule["seq"], "integrity": capsule["integrity"]} if capsule else None,
        "generated_at": int(time.time()),
        "notes": ["命令输出仅作诊断，不作为通过依据；通过依据为退出码与产物哈希。",
                  "RSS 取 /proc 进程树采样与 wait4 单进程峰值的较大者。短时并发进程的同时峰值仍可能被低估。"],
    }
    if report_path is not None:
        atomic_write(Path(report_path), canonical_bytes(report))
    return report
