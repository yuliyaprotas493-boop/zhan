#!/usr/bin/env python3
"""Hook 接收器: 被各 Agent 的 hook 调用 (stdin=payload JSON).
安装包 tools 或 CONSOLE_V9_DENY_ONLY=1 只接受 V9 已核对的本次拒绝。
须显式指定已准备的私有 CONSOLE_HOOK_INBOX，其他情况交回原客户端。
以下为原版独立部署的约定。
- PermissionRequest (Claude/Codex/Qoder/QoderCN/ZCode): 落 pending 卡, 等控制台写
  decisions/<id>.json, 按 HUD 格式回写 stdout; 超时/leave -> 无输出退出
  (交回原客户端自己问), 绝不擅自 allow.
- BeforeTool (Gemini, 无 PermissionRequest 事件): 只拦 run_shell_command/write_file/
  replace; 父进程带 --yolo/--approval-mode yolo 时只观测不拦 (用户已授权的会话不打扰),
  auto_edit 时写文件不拦; 其余落卡等批, allow->{"decision":"allow"},
  deny->{"decision":"deny","reason":...}, 超时/leave->{"decision":"ask"} 交回原生确认.
- 其他事件(UserPromptSubmit/PostToolUse/Stop/Notification/BeforeAgent...):
  记 events.jsonl, 无输出退出.
用法: hook_receiver.py <agent>   环境: CONSOLE_HOOK_HOLD_SEC 默认 300
决策文件格式: {"kind":"allow|deny|always|answer|approve_plan|keep_planning|leave",
               "message":"可选", "answers":{"<问题>":{"selected":[".."],"custom":".."}}, "acceptEdits":false}
"""
import json, os, sys, time, secrets
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CONSOLE_DATA_DIR", HERE.parent / "data"))
INBOX = Path(os.environ.get("CONSOLE_HOOK_INBOX", DATA / "hook-inbox"))
UNANSWERABLE = {"qoder": {"AskUserQuestion", "ExitPlanMode"},
                "qoder-cn": {"AskUserQuestion", "ExitPlanMode"},
                "zcode": {"ExitPlanMode"}}

def atomic_write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    os.replace(tmp, p)

GEMINI_HOLD_TOOLS = {"run_shell_command", "write_file", "replace"}
GEMINI_EDIT_TOOLS = {"write_file", "replace"}

def new_request_id():
    """Return an opaque, per-invocation ID for an approval decision path."""
    return secrets.token_hex(16)

def log_event(agent, sid, event, state, now, cwd):
    INBOX.mkdir(parents=True, exist_ok=True)
    with (INBOX / "events.jsonl").open("a") as f:
        f.write(json.dumps({"agent": agent, "sessionId": sid, "event": event,
                            "state": state, "atMs": now, "cwd": cwd},
                           ensure_ascii=False) + "\n")

def parent_cmdline():
    try:
        return Path(f"/proc/{os.getppid()}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except Exception:
        return ""

def wait_decision(card, hold):
    """落 pending 卡 -> 等 decisions/<id>.json -> 归档 done. 返回 decision 或 None."""
    rid = card["id"]
    pend = INBOX / "pending" / f"{rid}.json"
    atomic_write(pend, card)
    dec_file = INBOX / "decisions" / f"{rid}.json"
    deadline = time.time() + hold
    decision = None
    while time.time() < deadline:
        if dec_file.exists():
            try: decision = json.loads(dec_file.read_text())
            except Exception: decision = None
            break
        time.sleep(0.25)
    try:
        done = INBOX / "done"; done.mkdir(parents=True, exist_ok=True)
        atomic_write(done / f"{rid}.json", {**card, "decision": decision,
                                            "settledAtMs": int(time.time() * 1000)})
        pend.unlink(missing_ok=True)
    except Exception:
        pass
    return decision

def gemini_before_tool(payload, sid, now):
    tool = payload.get("tool_name") or ""
    inp = payload.get("tool_input") or {}
    if tool not in GEMINI_HOLD_TOOLS:
        return 0
    cmd = parent_cmdline()
    if "--yolo" in cmd or "--approval-mode yolo" in cmd or "--approval-mode=yolo" in cmd:
        log_event("gemini", sid, "BeforeTool", "running", now, payload.get("cwd"))
        return 0  # 已授权会话: 只观测, 不落卡不拦
    if tool in GEMINI_EDIT_TOOLS and ("--approval-mode auto_edit" in cmd
                                      or "--approval-mode=auto_edit" in cmd):
        return 0
    hold = float(os.environ.get("CONSOLE_HOOK_HOLD_SEC", "300"))
    rid = new_request_id()
    card = {"id": rid, "kind": "permission", "agent": "gemini", "sessionId": sid,
            "toolName": tool,
            "summary": inp.get("command") or inp.get("file_path") or inp.get("path") or tool,
            "detail": json.dumps(inp, ensure_ascii=False)[:4000],
            "questions": None, "plan": None, "cwd": payload.get("cwd"),
            "createdAtMs": now, "expiresAtMs": now + int(hold * 1000),
            "answerable": True, "answerHow": f"写 decisions/{rid}.json 即回写",
            "evidence": "live gemini BeforeTool hook"}
    decision = wait_decision(card, hold)
    if not decision or decision.get("kind") in (None, "leave"):
        print(json.dumps({"decision": "ask",
                          "reason": "控制台没批, 交回你确认"}, ensure_ascii=False))
    elif decision["kind"] in ("allow", "always"):
        print(json.dumps({"decision": "allow"}, ensure_ascii=False))
    elif decision["kind"] == "deny":
        reason = decision.get("message") or "控制台拒绝了这次工具调用"
        print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))
    else:
        print(json.dumps({"decision": "ask",
                          "reason": "控制台没批, 交回你确认"}, ensure_ascii=False))
    return 0

def _publish_private(folder, name, record):
    # The existing hook-inbox path is owned by the desktop. Never create a
    # directory, replace a record or write callback arguments to a log.
    tmp = "."+secrets.token_hex(16)+".tmp"
    fd = os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=folder)
    try:
        with os.fdopen(fd,"wb") as fp:
            fp.write(json.dumps(record,ensure_ascii=False,allow_nan=False).encode())
            fp.flush()
            os.fsync(fd)
        os.link(tmp,name,src_dir_fd=folder,dst_dir_fd=folder,follow_symlinks=False)
    finally:
        os.unlink(tmp,dir_fd=folder)
    os.fsync(folder)


def _wait_private(inbox, root, agent, tool, hold):
    with inbox._inbox(root) as (dirs,binding):
        rid = new_request_id()
        name = rid+".json"
        if any(inbox._read(dirs[k],name) is not None for k in ("done","decisions")):
            return False
        start = inbox.now()
        expires = start+int(hold*1000)
        deadline = time.monotonic()+hold
        # Do not persist real session identifiers, command names, inputs or paths.
        card = dict(id=rid,agent=agent,kind="permission",sessionId="private",
                    toolName=tool if agent=="gemini" else "permission",
                    createdAtMs=start,expiresAtMs=expires,answerable=True,v9="deny-only/v1",
                    evidence="live gemini BeforeTool hook" if agent=="gemini" else "live hook PermissionRequest")
        _publish_private(dirs["pending"],name,card)
        while time.monotonic()<deadline and inbox.now()<expires:
            # Pin the original directory handles and re-check their binding
            # before accepting a decision. _row validates the entire receipt.
            decision = inbox._read(dirs["decisions"],name)
            if decision is None:
                time.sleep(min(0.25,max(0,deadline-time.monotonic())))
                continue
            with inbox._inbox(root) as (current,scope):
                if scope!=binding:
                    return False
                row, source = inbox._row(current,scope,name)
                if (row["state"]!="sent" or source!=inbox.digest(card) or
                        decision!=inbox._refusal(row["id"],source,start,expires,decision["sentAtMs"])):
                    return False
                settled = inbox.now()
                if not decision["sentAtMs"]<=settled<expires or time.monotonic()>=deadline:
                    return False
                _publish_private(current["done"],name,dict(card,decision=decision,settledAtMs=settled))
                if inbox._read(current["pending"],name)==card:
                    os.unlink(name,dir_fd=current["pending"])
                return True
    return False


def _private_main(agent, packaged):
    root = Path(os.environ.get("CONSOLE_HOOK_INBOX",""))
    if not root.is_absolute():
        return
    sys.dont_write_bytecode = True
    backend = HERE.parent/"backend" if packaged else HERE.parent
    sys.path.insert(0,str(backend))
    from stage_e import approval_inbox as inbox
    hold = float(os.environ.get("CONSOLE_HOOK_HOLD_SEC","300"))
    if not 0.001<=hold<=86400:
        return
    raw = sys.stdin.read(1048577)
    if len(raw)>1048576:
        return
    payload = json.loads(raw,object_pairs_hook=inbox.unique)
    event = payload.get("hook_event_name") or payload.get("event")
    tool = payload.get("tool_name") or payload.get("toolName")
    if not isinstance(tool,str) or not tool.strip():
        return
    if agent=="gemini":
        if event!="BeforeTool" or tool not in GEMINI_HOLD_TOOLS:
            return
        cmd = parent_cmdline()
        if ("--yolo" in cmd or "--approval-mode yolo" in cmd or "--approval-mode=yolo" in cmd or
                tool in GEMINI_EDIT_TOOLS and ("--approval-mode auto_edit" in cmd or "--approval-mode=auto_edit" in cmd)):
            return
    elif (agent not in inbox._PLAIN or event!="PermissionRequest" or
          tool in ("AskUserQuestion","ExitPlanMode")):
        return
    if _wait_private(inbox,root,agent,tool,hold):
        if agent=="gemini":
            print(json.dumps({"decision":"deny","reason":"用户拒绝了本次工具调用"}))
        else:
            print(json.dumps({"hookSpecificOutput":{"hookEventName":"PermissionRequest",
                                                   "decision":{"behavior":"deny"}}}))


def main():
    agent = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    packaged = HERE.name=="tools" and (HERE.parent/"manifest.json").exists()
    if packaged or os.environ.get("CONSOLE_V9_DENY_ONLY")=="1":
        try:
            _private_main(agent,packaged)
        except Exception:
            pass  # Missing package, bad record or unsafe storage: no callback.
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    event = payload.get("hook_event_name") or payload.get("event") or ""
    sid = payload.get("session_id") or payload.get("sessionId") or ""
    now = int(time.time() * 1000)
    if agent == "gemini" and event == "BeforeTool":
        return gemini_before_tool(payload, sid, now)
    if event != "PermissionRequest":
        state = {"UserPromptSubmit": "running", "PostToolUse": "running",
                 "BeforeAgent": "running", "AfterTool": "running",
                 "Stop": "idle", "SessionEnd": "idle", "AfterAgent": "idle"}.get(event)
        if event == "Notification" and "permission" in json.dumps(payload)[:500]:
            state = "waiting"
        INBOX.mkdir(parents=True, exist_ok=True)
        with (INBOX / "events.jsonl").open("a") as f:
            f.write(json.dumps({"agent": agent, "sessionId": sid, "event": event,
                                "state": state, "atMs": now, "cwd": payload.get("cwd")},
                               ensure_ascii=False) + "\n")
        return 0
    tool = payload.get("tool_name") or payload.get("toolName") or ""
    if tool in UNANSWERABLE.get(agent, set()):
        return 0  # HUD 标 unanswerable: 不拦截, 回原客户端
    inp = payload.get("tool_input") or payload.get("toolInput") or {}
    kind = "question" if tool == "AskUserQuestion" else "plan" if tool == "ExitPlanMode" else "permission"
    rid = new_request_id()
    hold = float(os.environ.get("CONSOLE_HOOK_HOLD_SEC", "300"))
    card = {"id": rid, "kind": kind, "agent": agent, "sessionId": sid, "toolName": tool,
            "summary": ((inp.get("questions") or [{}])[0].get("question") if kind == "question"
                        else (inp.get("plan") or inp.get("command") or inp.get("file_path") or tool)),
            "detail": json.dumps(inp, ensure_ascii=False)[:4000],
            "questions": inp.get("questions"), "plan": inp.get("plan"),
            "cwd": payload.get("cwd"), "createdAtMs": now,
            "expiresAtMs": now + int(hold * 1000), "answerable": True,
            "answerHow": f"写 decisions/{rid}.json 即回写", "evidence": "live hook PermissionRequest"}
    pend = INBOX / "pending" / f"{rid}.json"
    atomic_write(pend, card)
    dec_file = INBOX / "decisions" / f"{rid}.json"
    deadline = time.time() + hold
    decision = None
    while time.time() < deadline:
        if dec_file.exists():
            try: decision = json.loads(dec_file.read_text())
            except Exception: decision = None
            break
        time.sleep(0.25)
    # 归档
    try:
        done = INBOX / "done"; done.mkdir(parents=True, exist_ok=True)
        atomic_write(done / f"{rid}.json", {**card, "decision": decision,
                                            "settledAtMs": int(time.time() * 1000)})
        pend.unlink(missing_ok=True)
    except Exception:
        pass
    if not decision or decision.get("kind") in (None, "leave"):
        return 0  # 无意见: 原客户端自己问
    kind_d = decision["kind"]; out = {}
    if kind_d == "allow":
        out = {"behavior": "allow"}
    elif kind_d == "deny":
        out = {"behavior": "deny"}
        if decision.get("message"):
            out["message"] = f"The user denied this tool call in the console. Their reply: {decision['message']}"
    elif kind_d == "always":
        sug = next((s for s in payload.get("permission_suggestions") or []
                    if s.get("type") == "addRules" and s.get("behavior") == "allow"), None)
        if not sug: return 0
        out = {"behavior": "allow", "updatedPermissions": [sug]}
    elif kind_d == "approve_plan":
        out = {"behavior": "allow", "updatedInput": inp}
        if decision.get("acceptEdits"):
            out["updatedPermissions"] = [{"type": "setMode", "mode": "acceptEdits", "destination": "session"}]
    elif kind_d == "keep_planning":
        note = decision.get("message") or "They want to keep planning."
        out = {"behavior": "deny", "message": f"The user reviewed this plan in the console and did not approve it. {note}"}
    elif kind_d == "answer":
        answers = {}
        for q, a in (decision.get("answers") or {}).items():
            words = list(a.get("selected") or [])
            if a.get("custom"): words.append(a["custom"])
            answers[q] = ", ".join(words)
        out = {"behavior": "allow", "updatedInput": {**inp, "answers": answers}}
    else:
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": out}},
                     ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
