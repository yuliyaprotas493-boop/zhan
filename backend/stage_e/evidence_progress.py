"""Stage F · 证据感知进展判定与单模型/多工位动态选择（Evidence-Aware Progress）。

与第九轮“连续两轮未改文件即停止”不同：有效调查、验证与发现新证据都算真实进展——
读取此前未见过的文件/切片、运行新的诊断/基准命令、观察到新的失败或发现、修改交付物。
只有真正卡住时才止损：
- 同一工具 + 同一参数连续重复 >= 3 次，且输出/证据完全相同（没有任何新输出）；
- 同一未变化的失败签名上，有界修复次数已耗尽（沿用验收模块的修复上限，不另设固定步数）。
默认单强模型快速路径；仅在模型自主判断需要时调用 spawn_helper（独立复核/定向调查），不固定分工。
"""
from __future__ import annotations

import hashlib
import re
import json

REPEAT_LIMIT = 3
EDIT_TOOLS = ("write_file", "patch_file")
INVESTIGATE_TOOLS = ("read_file", "list_files", "run_sandbox", "spawn_helper")


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _stable_output(out: dict) -> dict:
    if not isinstance(out, dict):
        return {"raw": str(out)}
    return {k: v for k, v in out.items() if k not in ("elapsedMs", "invocationId", "durationMs", "peakTreeRssKb")}


def new_state() -> dict:
    return {"seenEvidence": [], "repeatKey": None, "repeatCount": 0, "events": [], "helpers": [],
            "stopLoss": None, "investigationTurns": 0}


def observe_call(state: dict, step: int, tool: str, args: dict, out: dict) -> dict:
    """记录一次工具调用，返回 {"progress": bool, "kind": str, "newEvidence": bool}。"""
    state = state if isinstance(state, dict) else new_state()
    args = args if isinstance(args, dict) else {}
    out = out if isinstance(out, dict) else {"raw": str(out)}
    fp = content_fingerprint(tool, args, out)
    out_d = fp
    call_key = tool + ":" + _digest(normalize_volatile(json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)))
    if state.get("repeatKey") == call_key + ":" + out_d:
        state["repeatCount"] = int(state.get("repeatCount", 1)) + 1
    else:
        state["repeatKey"], state["repeatCount"] = call_key + ":" + out_d, 1
    seen = set(state.get("seenEvidence") or [])
    evidence_id, kind = None, "no_new_evidence"
    ok = bool(out.get("ok", True))
    if tool in EDIT_TOOLS and ok:
        evidence_id, kind = f"edit:{args.get('path')}:{out.get('sha256Prefix') or out_d}", "deliverable_edit"
    elif tool == "read_file" and ok:
        evidence_id = f"read:{fp}"
        kind = "investigation_read"
    elif tool == "list_files" and ok:
        evidence_id, kind = f"list:{fp}", "investigation_list"
    elif tool == "run_sandbox":
        evidence_id = f"run:{fp}"
        kind = "verification_run" if out.get("exitCode") in (0, None) and ok else "new_failure_observed"
    elif tool == "spawn_helper" and ok:
        evidence_id, kind = f"helper:{out_d}", "helper_finding"
        state.setdefault("helpers", []).append({"step": step, "role": args.get("role") or "reviewer"})
    elif tool == "checkpoint_phase" and ok:
        evidence_id, kind = f"phase:{out_d}", "phase_checkpoint"
    elif not ok:
        evidence_id, kind = f"error:{tool}:{out_d}", "new_failure_observed"
    new = bool(evidence_id) and evidence_id not in seen
    if new:
        seen.add(evidence_id)
        state["seenEvidence"] = sorted(seen)
    if new and kind.startswith("investigation"):
        state["investigationTurns"] = int(state.get("investigationTurns", 0)) + 1
    rec = {"step": step, "tool": tool, "progress": new, "kind": kind if new else "no_new_evidence",
           "repeatCount": state["repeatCount"]}
    state.setdefault("events", []).append(rec)
    state["events"] = state["events"][-200:]
    if state["repeatCount"] >= REPEAT_LIMIT:
        state["stopLoss"] = {"stop_loss": True, "reason": f"identical_tool_call_repeated:{state['repeatCount']}",
                             "tool": tool, "step": step}
    return rec


def acceptance_progress(state: dict, step: int, status: str, failure_signature: str | None) -> bool:
    """新的验收结论/失败签名也是新证据。"""
    eid = f"accept:{status}:{failure_signature}"
    seen = set(state.get("seenEvidence") or [])
    if eid in seen:
        return False
    seen.add(eid)
    state["seenEvidence"] = sorted(seen)
    state.setdefault("events", []).append({"step": step, "tool": "acceptance", "progress": True,
                                           "kind": "acceptance_" + str(status)})
    return True


def stuck(state: dict) -> dict:
    sl = (state or {}).get("stopLoss")
    return sl if sl and sl.get("stop_loss") else {"stop_loss": False}


def station_mode(state: dict, model_requested_helper: bool = False) -> dict:
    """单强模型为默认快速路径；只有模型主动请求 spawn_helper 时才进入多工位。"""
    helpers = len((state or {}).get("helpers") or [])
    if model_requested_helper or helpers:
        return {"mode": "multi_station_on_demand", "helpers": helpers, "mandatory": False}
    return {"mode": "single_strong_model", "helpers": 0, "mandatory": False}


def summary(state: dict) -> dict:
    ev = (state or {}).get("events") or []
    kinds: dict[str, int] = {}
    for e in ev:
        if e.get("progress"):
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    return {"calls": len(ev), "progressCalls": sum(1 for e in ev if e.get("progress")), "progressKinds": kinds,
            "investigationTurns": (state or {}).get("investigationTurns", 0),
            "station": station_mode(state), "stopLoss": (state or {}).get("stopLoss")}


EXCERPT_CHARS = 1400
MAX_EXCERPTS = 6
MAX_EXCERPT_TOTAL = 7000


def remember_excerpt(gdir, step: int, tool: str, args: dict, out: dict) -> None:
    """长目标调查的关键事实保留：把读取切片/诊断输出的有界摘录落盘，供后续步骤与接手会话使用。

    只在启用动态检查点的长目标上开启；摘录是磁盘事实的引用副本，不代表验证结论。
    """
    from .orchestrator import read_json, write_json
    from pathlib import Path
    if not (Path(gdir) / "phase-checkpoint.json").is_file() or not isinstance(out, dict):
        return
    args = args if isinstance(args, dict) else {}
    if tool == "read_file" and out.get("ok"):
        key = f"read {out.get('path')} L{out.get('offset')}+{out.get('returnedLines')}"
        text = str(out.get("content") or "")
    elif tool == "run_sandbox":
        key = "run " + str(args.get("command") or "")[:120]
        text = (str(out.get("stdout") or "") + ("\n[stderr] " + str(out.get("stderr")) if out.get("stderr") else ""))
        key += f" exit={out.get('exitCode')}"
    else:
        return
    if len(text) > EXCERPT_CHARS:
        text = text[:EXCERPT_CHARS * 2 // 3] + "\n…[摘录截断，完整内容见磁盘引用]…\n" + text[-EXCERPT_CHARS // 3:]
    path = Path(gdir) / "evidence-excerpts.json"
    items = [x for x in (read_json(path, []) or []) if x.get("key") != key]
    items.append({"key": key, "step": step, "text": text})
    write_json(path, items[-40:])


def excerpt_block(gdir) -> str | None:
    from .orchestrator import read_json
    from pathlib import Path
    items = read_json(Path(gdir) / "evidence-excerpts.json", []) or []
    if not items:
        return None
    chosen, total = [], 0
    for x in reversed(items):
        size = len(x.get("text") or "")
        if len(chosen) >= MAX_EXCERPTS or total + size > MAX_EXCERPT_TOTAL:
            break
        chosen.append(x)
        total += size
    lines = ["【近期调查/诊断摘录（磁盘事实副本，按时间从早到晚；不要重复读取同一内容，请把结论写入工作笔记或继续推进）】"]
    for x in reversed(chosen):
        lines.append(f"--- 第 {x.get('step')} 步 {x.get('key')}")
        lines.append(str(x.get("text") or ""))
    return "\n".join(lines)



# ---- 调用身份与内容证据分离：归一化易变元数据后再做内容指纹 ----
_VOLATILE = [
    (re.compile(r"\.stage_e_logs/(?:env|accept|host)-\d+(?:-\d+)?\.(stdout|stderr)\.txt"), r".stage_e_logs/<log>.\1.txt"),
    (re.compile(r"env-logs/(?:env|accept|host)-\d+(?:-\d+)?\.(stdout|stderr)\.txt"), r"env-logs/<log>.\1.txt"),
    (re.compile(r"\b(?:env|accept|a2|host)-\d+(?:-\d+)?\b"), "<invocation>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"), "<timestamp>"),
    (re.compile(r"\b(?:pid|PID)[=: ]+\d+"), "pid=<pid>"),
    (re.compile(r"(?:/tmp|/var/tmp)/[\w.-]+"), "<tmpdir>"),
    (re.compile(r"\bstep[=: ]+\d+", re.I), "step=<n>"),
    (re.compile(r"第\s*\d+\s*步"), "第<n>步"),
]
_IDENTITY_KEYS = ("elapsedMs", "invocationId", "durationMs", "peakTreeRssKb", "stdoutLog", "stderrLog", "at",
                  "callNo", "startedAt", "finishedAt")


def normalize_volatile(text) -> str:
    s = str(text if text is not None else "")
    for rx, rep in _VOLATILE:
        s = rx.sub(rep, s)
    return s


def content_fingerprint(tool: str, args: dict, out: dict) -> str:
    """内容证据指纹：去掉日志路径编号、时间戳、PID、步号、临时目录等调用身份信息。"""
    args = args if isinstance(args, dict) else {}
    out = out if isinstance(out, dict) else {"raw": str(out)}
    stable = {k: v for k, v in out.items() if k not in _IDENTITY_KEYS}
    if tool == "read_file":
        ident = {"path": normalize_volatile(out.get("path") or args.get("path")), "offset": out.get("offset"),
                 "returnedLines": out.get("returnedLines")}
    elif tool == "run_sandbox":
        ident = {"command": normalize_volatile(args.get("command") or "")}
    else:
        ident = {k: normalize_volatile(v) if isinstance(v, str) else v for k, v in sorted(args.items())
                 if k not in ("content",)}
    return _digest({"tool": tool, "ident": ident, "out": json.loads(normalize_volatile(json.dumps(stable, ensure_ascii=False, sort_keys=True, default=str)))})


_REVISION_SKIP = (".stage_e_logs", ".stage_e_host_checks", "__pycache__", ".pytest_cache")


def candidate_revision(candidate_dir) -> str:
    """候选成果版本：只由真实候选文件路径与内容决定，排除内部日志与宿主检查临时目录。"""
    from pathlib import Path
    root = Path(candidate_dir)
    h = hashlib.sha256()
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root)
            if any(part in _REVISION_SKIP for part in rel.parts) or p.suffix in (".pyc", ".pyo"):
                continue
            if p.is_file() and not p.is_symlink():
                h.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return "cr-" + h.hexdigest()[:20]


def note_candidate_revision(state: dict, revision: str, step: int) -> bool:
    """记录候选版本；只有真实内容变化才推进。返回本步是否发生真实成果修改。"""
    hist = state.setdefault("candidateRevisions", [])
    prev = state.get("candidateRevision")
    if prev is None:
        state["candidateRevision"] = revision
        hist.append({"step": step, "revision": revision, "event": "baseline"})
        return False
    if prev == revision:
        return False
    state["candidateRevision"] = revision
    hist.append({"step": step, "revision": revision, "previous": prev, "event": "content_changed"})
    state["deliverableEdits"] = int(state.get("deliverableEdits", 0)) + 1
    return True


def update_working_state(gdir, step: int, assistant_text: str, calls: list[dict], prog: dict,
                         acceptance: dict | None, current_revision: str) -> dict:
    """结构化工作状态：当前假设、反证、关键证据、下一项可验证动作；分开记录调查证据、成果修改、宿主验收。"""
    from pathlib import Path
    from .orchestrator import read_json, write_json
    path = Path(gdir) / "working-state.json"
    ws = read_json(path, None) or {"investigationEvidence": [], "counterEvidence": [], "deliverableEdits": []}
    note = " ".join(str(assistant_text or "").split())
    if note:
        ws["currentHypothesis"] = note[:400]
    for c in calls or []:
        tool, out = c.get("tool"), c.get("out") if isinstance(c.get("out"), dict) else {}
        if tool in EDIT_TOOLS:
            continue
        fp = content_fingerprint(tool, c.get("args") or {}, out)
        entry = {"fp": fp, "step": step, "tool": tool, "target": normalize_volatile(
            (c.get("args") or {}).get("path") or str((c.get("args") or {}).get("command") or "")[:100]),
            "ok": bool(out.get("ok", True)), "exitCode": out.get("exitCode")}
        lst = ws["investigationEvidence"]
        if not any(e["fp"] == fp for e in lst):
            lst.append(entry)
        if (not entry["ok"]) or (entry["exitCode"] not in (0, None)):
            if not any(e["fp"] == fp for e in ws["counterEvidence"]):
                ws["counterEvidence"].append(entry)
    ws["investigationEvidence"] = ws["investigationEvidence"][-30:]
    ws["counterEvidence"] = ws["counterEvidence"][-10:]
    edits = prog.get("candidateRevisions") or []
    ws["deliverableEdits"] = [e for e in edits if e.get("event") == "content_changed"][-10:]
    ws["candidateRevision"] = current_revision
    if isinstance(acceptance, dict) and acceptance.get("overallStatus"):
        bound = acceptance.get("candidateRevision")
        stale = bound is not None and bound != current_revision
        ws["goalAchievement"] = {"hostAcceptance": acceptance.get("overallStatus"), "boundCandidateRevision": bound,
                                 "stale": stale,
                                 "verified": acceptance.get("overallStatus") == "passed" and not stale}
        failed = [str(r.get("id")) for r in acceptance.get("requirements") or [] if r.get("status") != "passed"]
        ws["nextVerifiableAction"] = ("针对未通过项修改成果并重新验证: " + ", ".join(failed[:6])) if failed and not stale \
            else ("候选内容已变化，需对当前 candidateRevision 重新验收" if stale else "宿主验收已通过当前版本，可 finish")
    else:
        ws.setdefault("goalAchievement", {"hostAcceptance": "not_checked", "verified": False})
        ws.setdefault("nextVerifiableAction", "继续调查或写出/修改成果；目标是否达成只由宿主验收判定")
    ws["step"] = step
    write_json(path, ws)
    return ws


def working_state_block(gdir) -> str | None:
    from pathlib import Path
    from .orchestrator import read_json
    ws = read_json(Path(gdir) / "working-state.json", None)
    if not ws:
        return None
    lines = ["【结构化工作状态（压缩摘要；完整近期结果只在上一轮展示，更早内容在磁盘引用中，可用 read_file 按需读取）】",
             f"candidateRevision={ws.get('candidateRevision')}"]
    if ws.get("currentHypothesis"):
        lines.append("上一轮模型说明/假设: " + ws["currentHypothesis"])
    inv = ws.get("investigationEvidence") or []
    lines.append(f"(a) 调查证据 {len(inv)} 条（去重后）: " + "; ".join(
        f"#{e['step']} {e['tool']} {e['target']}" + (f" exit={e['exitCode']}" if e.get("exitCode") is not None else "")
        for e in inv[-8:]) if inv else "(a) 调查证据: 无")
    ce = ws.get("counterEvidence") or []
    if ce:
        lines.append("反证/失败发现: " + "; ".join(f"#{e['step']} {e['tool']} {e['target']} exit={e.get('exitCode')}" for e in ce[-5:]))
    ed = ws.get("deliverableEdits") or []
    lines.append(f"(b) 真实成果修改 {len(ed)} 次: " + (", ".join(f"#{e['step']}->{e['revision']}" for e in ed[-5:]) or "无"))
    ga = ws.get("goalAchievement") or {}
    lines.append(f"(c) 宿主验收: {ga.get('hostAcceptance')}，绑定版本={ga.get('boundCandidateRevision')}，"
                 f"stale={ga.get('stale', False)}，当前版本已验证达成={ga.get('verified', False)}")
    lines.append("下一项可验证动作: " + str(ws.get("nextVerifiableAction") or ""))
    return "\n".join(lines)
