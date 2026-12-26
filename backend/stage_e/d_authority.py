"""Stage E Closure · Track 3 统一底座：D/E 共用同一权威目标与控制状态。

- 单一事实源：直接读取 D 阶段 ChannelTasks 中的目标根任务（复用 stage_e.authority.read_authority），
  不另建第二套控制状态，不做数据库迁移。
- 控制分类（control）：
  - active               允许继续
  - revised              仍允许继续，但 D 计划版本高于 E 已知版本，E 必须先采纳 revisedInstruction
  - paused_by_authority  D 暂停：在恢复前阻止新的模型调用、文件写入与沙箱运行
  - revoked_by_authority D 撤销/取消/停止/失败/完成、授权摘要变化、目标退出登记：终态硬停止，
    同时阻止候选提交；一旦观察到即为终态，之后即使 D 状态变化也不再放行（记录在 E 目标目录）。
  - authority_unreadable 无法确认权威状态：fail-closed 阻止。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import authority

PAUSED_STATES = ("paused",)
REVOKED_STATES = ("cancelled", "canceled", "revoked", "stopped", "aborted", "failed", "completed",
                  "unenrolled", "authorization_changed")
TERMINAL_FILE = "d-authority-terminal.json"
KNOWN_FILE = "d-authority-known.json"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(path)


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    try:
        for line in path.read_text("utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    rows.append({"_corrupt": line[:200]})
    except OSError:
        pass
    return rows


def revised_instruction(snap: dict) -> str:
    """D 当前权威目标原文：objective + 各步骤指令 + 最近一次修订证据。"""
    parts = []
    if snap.get("objective"):
        parts.append(str(snap["objective"]))
    for s in snap.get("steps") or []:
        if s.get("instruction"):
            parts.append(f"[{s.get('key')}] {s['instruction']}")
    hist = snap.get("history") or []
    if hist and hist[-1].get("evidence"):
        parts.append("修订依据：" + str(hist[-1]["evidence"]))
    return "\n".join(parts)


def classify(snap: dict, known_plan_revision: int | None = None) -> dict:
    if not snap.get("ok"):
        return {"control": "authority_unreadable", "allowed": False, "terminal": False,
                "reason": "authority_unreadable: " + str(snap.get("error"))}
    state = snap.get("state")
    if state in REVOKED_STATES:
        return {"control": "revoked_by_authority", "allowed": False, "terminal": True,
                "reason": "d_authority_" + str(state)}
    if state in PAUSED_STATES:
        return {"control": "paused_by_authority", "allowed": False, "terminal": False,
                "reason": "d_authority_paused"}
    pr = snap.get("planRevision")
    if known_plan_revision is not None and isinstance(pr, int) and pr > int(known_plan_revision):
        return {"control": "revised", "allowed": True, "terminal": False, "reason": None}
    return {"control": "active", "allowed": True, "terminal": False, "reason": None}


def read_d_goal_authority(d_goal_id: str, config_path: str, *, known_plan_revision: int | None = None,
                          e_goal_dir: str | Path | None = None) -> dict:
    """读取 D 权威目标实时状态并分类。e_goal_dir 给出时：记住已知 planRevision，并持久化终态撤销。"""
    gdir = Path(e_goal_dir) if e_goal_dir else None
    known = _read_json(gdir / KNOWN_FILE, {}) if gdir else {}
    if known_plan_revision is None and isinstance(known.get("planRevision"), int):
        known_plan_revision = known["planRevision"]
    snap = authority.read_authority(d_goal_id, config_path)
    cls = classify(snap, known_plan_revision)
    out = {"dGoalId": d_goal_id, "dState": snap.get("state"), "planRevision": snap.get("planRevision"),
           "knownPlanRevision": known_plan_revision, "digest": snap.get("digest"),
           "objective": snap.get("objective"), "revisedInstruction": revised_instruction(snap) if snap.get("ok") else None,
           "history": snap.get("history") or [], **cls}
    out["revised"] = bool(known_plan_revision is not None and isinstance(snap.get("planRevision"), int)
                          and snap["planRevision"] > known_plan_revision)
    if gdir is not None:
        term = _read_json(gdir / TERMINAL_FILE, None)
        if term and term.get("dGoalId") == d_goal_id:
            out.update(control="revoked_by_authority", allowed=False, terminal=True,
                       reason=term.get("reason"), terminalSince=term.get("at"))
        elif cls["terminal"]:
            _write_json(gdir / TERMINAL_FILE, {"dGoalId": d_goal_id, "reason": cls["reason"],
                                               "dState": snap.get("state"), "at": int(time.time())})
        if not known and snap.get("ok"):
            base = known_plan_revision if known_plan_revision is not None else snap.get("planRevision")
            if isinstance(base, int):
                _write_json(gdir / KNOWN_FILE, {"dGoalId": d_goal_id, "planRevision": base})
    return out


def adopt_revision(e_goal_dir: str | Path, auth: dict) -> dict:
    """E 采纳 D 最新权威版本：更新已知 planRevision，并留审计记录。"""
    gdir = Path(e_goal_dir)
    pr = auth.get("planRevision")
    _write_json(gdir / KNOWN_FILE, {"dGoalId": auth.get("dGoalId"), "planRevision": pr})
    rec = {"at": int(time.time()), "event": "revision_adopted", "dGoalId": auth.get("dGoalId"),
           "fromPlanRevision": auth.get("knownPlanRevision"), "planRevision": pr}
    append_jsonl(gdir / "d-authority-audit.jsonl", rec)
    return rec
