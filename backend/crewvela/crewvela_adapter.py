#!/usr/bin/env python3
"""CrewVela 真会话统一适配器 (2026-12-14)
给成员名+消息 -> 真 CLI 一问一答 -> 回复落盘 JSONL。
钱的规矩: 免费/订阅优先; 付费中转永不使用; Claude Code 无订阅登录时硬拒绝,
有订阅时单次 --max-budget-usd 0.50 封顶。
用法:
  crewvela_adapter.py members
  crewvela_adapter.py ask --member gemini --message "你好"
  crewvela_adapter.py group --mode sequential|parallel --message "@gemini 问题 @opencode-free 问题"
  crewvela_adapter.py handoff --from opencode-free --to gemini --message "任务"
  crewvela_adapter.py template --name daily|handoff|review|broadcast [--send-to gemini] --vars k=v,k2=v2
  crewvela_adapter.py daily [--out 日报.md]
  crewvela_adapter.py search --keyword CREWVELA
落盘: CREWVELA_DATA_DIR(默认同目录 data/) 下 messages.jsonl (每条真回复一行) + results/<id>.json
"""
import argparse, concurrent.futures, json, os, re, shutil, subprocess, sys, time, uuid
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
EVID = os.environ.get("CREWVELA_DATA_DIR", os.path.join(BASE, "data"))
SANDBOX = os.path.join(EVID, "sandbox")
LOG = os.path.join(EVID, "messages.jsonl")
CST = timezone(timedelta(hours=8))
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b\][^\x07]*\x07")
PATH = os.path.expanduser("~/.npm-global/bin") + ":" + os.path.expanduser("~/.local/bin") + ":" + os.path.expanduser("~/.opencode/bin") + ":" + os.environ.get("PATH", "")

def _gemini_env(env):
    # 免费 Key 只在子进程环境里用, 永不打印/落盘
    p = os.environ.get("GEMINI_CLI_CONFIG", os.path.expanduser("~/.config/gemini-api-cli/config.json"))
    try:
        env["GEMINI_API_KEY"] = json.load(open(p))["apiKey"]
    except Exception:
        pass
    return env

MEMBERS = {
 "opencode-free": ("OpenCode免费", "OpenCode 免费模型 (OPENCODE_FREE_MODEL 指定)",
   lambda m: ["opencode", "run", "--format", "json", "-m", os.environ.get("OPENCODE_FREE_MODEL", "opencode/example-free-model"), m], None, 240),
 "qoder-cn": ("Qoder国内", "Qoder CN 订阅/额度 (qoderclicn)",
   lambda m: ["qoderclicn", "-p", "--dangerously-skip-permissions", m],
   lambda e: {**e, "QODERCN_CONFIG_DIR": os.environ.get("QODERCN_CONFIG_DIR", os.path.expanduser("~/.qoder-cn"))}, 240),
 "qoder-intl": ("Qoder国际", "Qoder 国际订阅/额度 (qodercli)",
   lambda m: ["qodercli", "-p", "--dangerously-skip-permissions", m], None, 240),
 "gemini": ("Gemini", "Gemini 免费 Key (GEMINI_MODEL 指定)",
   lambda m: ["gemini", "-p", m, "-m", os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"), "-o", "json", "--skip-trust", "--approval-mode", "plan"], _gemini_env, 180),
 "minimax-mcode": ("MiniMax", "MiniMax 订阅 (mcode exec)",
   lambda m: ["mcode", "exec", "--mode", "lightweight", "--timeout", "150s", "--max-steps", "3", "--output-format", "text", m], None, 200),
 "glm": ("GLM", "GLM (经 OpenCode, GLM_MODEL 指定 provider/model)",
   lambda m: ["opencode", "run", "--format", "json", "-m", os.environ.get("GLM_MODEL", "example-provider/glm-example"), m], None, 240),
 "zcode": ("ZCode", "ZCode 订阅/试用 (zcode -p, GLM 系)",
   lambda m: ["zcode", "--json", "--mode", "plan", "--no-color", "--prompt", m], None, 240),
 "codex": ("Codex", "Codex 订阅 (CODEX_CMD/CODEX_MODEL 指定)",
   lambda m: [os.environ.get("CODEX_CMD", "codex"), "exec", "-m", os.environ.get("CODEX_MODEL", "example-codex-model"), m], None, 180),
 "claude-code": ("ClaudeCode", "Claude 订阅(未登录则拒绝; 付费中转禁用) 单次上限$0.50",
   lambda m: ["claude", "-p", m, "--output-format", "json", "--max-budget-usd", "0.50"], None, 180),
}
ALIASES = {"opencode": "opencode-free", "qoder": "qoder-cn", "minimax": "minimax-mcode", "claude": "claude-code"}

def canon(name):
    n = ALIASES.get(name.strip().lower(), name.strip().lower())
    if n not in MEMBERS:
        raise SystemExit(f"未知成员 {name!r}; 可用: {', '.join(MEMBERS)}")
    return n

def _deep_text(obj):
    best = ""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("response", "result", "text", "content", "message", "output", "answer") and isinstance(v, str) and len(v) > len(best):
                best = v
            else:
                c = _deep_text(v)
                if len(c) > len(best):
                    best = c
    elif isinstance(obj, list):
        for v in obj:
            c = _deep_text(v)
            if len(c) > len(best):
                best = c
    return best

def extract(member, stdout):
    s = ANSI.sub("", stdout or "").strip()
    if member in ("opencode-free", "glm"):
        texts = []
        for line in s.splitlines():
            try:
                ev = json.loads(line)
            except Exception:
                continue
            part = ev.get("part") or {}
            if ev.get("type") == "text" and part.get("text"):
                texts.append(part["text"])
            elif ev.get("type") == "error":
                return "[error] provider error"
        return "\n".join(texts).strip()
    try:
        return _deep_text(json.loads(s)).strip() or s
    except Exception:
        pass
    for line in s.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                t = _deep_text(json.loads(line))
                if t:
                    return t.strip()
            except Exception:
                pass
    return s

def ask(member, message, kind="ask", extra=None, *, free_model=None):
    os.makedirs(SANDBOX, exist_ok=True)
    os.makedirs(os.path.join(EVID, "results"), exist_ok=True)
    member = canon(member)
    zh, funding, build, envfn, timeout = MEMBERS[member]
    rid = datetime.now(CST).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    rec = {"id": rid, "ts": datetime.now(CST).isoformat(timespec="seconds"), "kind": kind,
           "member": member, "member_zh": zh, "funding": funding, "message": message,
           "ok": False, "reply": "", "exit": None, "duration_s": None, "error": "",
           "dispatchStarted": False}
    if extra:
        rec.update(extra)
    if member == "claude-code":
        env = {**os.environ, "PATH": PATH}
        try:
            st = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=30, env=env)
            logged = json.loads(st.stdout).get("loggedIn") is True
        except Exception as e:
            logged, rec["error"] = False, f"auth status 失败: {e}"
        if not logged:
            rec["error"] = rec["error"] or "未登录 Claude 订阅(auth status loggedIn=false); 付费中转路线禁用, 未发起调用"
            rec["duration_s"] = 0
            return _persist(rec)
    argv = build(message)
    if free_model is not None:
        if member not in ("gemini", "opencode-free"):
            raise ValueError("incorrect free adapter")
        argv[4 if member == "gemini" else 5] = free_model
        rec["model"] = free_model
    if member == "codex":
        sys.path.insert(0, os.path.join(os.path.dirname(BASE), "orca"))
        from dispatch_routes import codex_route
        route = codex_route()
        model = os.getenv("CODEX_MODEL", "").strip()
        if not route or not model or model == "example-codex-model" or model.startswith("-"):
            rec.update(error="Codex 网关或模型未核实，未发送", duration_s=0)
            return _persist(rec)
        name, url = route
        argv = [argv[0], "exec", "-c", "model_provider=" + json.dumps(name),
                "-c", "model_providers." + name + ".base_url=" + json.dumps(url),
                "-m", model, "--", message]
    rec["command"] = member + " <private arguments>"
    env = {**os.environ, "PATH": PATH}
    if envfn:
        env = envfn(env)
    if free_model is not None and member == "gemini" and not env.get("GEMINI_API_KEY", "").strip():
        rec.update(error="Gemini 凭据缺失，未发送", duration_s=0)
        return _persist(rec)
    t0 = time.time()
    try:
        rec["dispatchStarted"] = True
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=SANDBOX, env=env, stdin=subprocess.DEVNULL)
        rec["exit"] = p.returncode
        rec["reply"] = extract(member, p.stdout)
        rec["stderr_tail"] = "" if member == "codex" else ANSI.sub("", p.stderr or "").strip()[-500:]
        rec["ok"] = p.returncode == 0 and bool(rec["reply"]) and not rec["reply"].startswith("[error]")
        if not rec["ok"] and not rec["error"]:
            rec["error"] = (rec["stderr_tail"] or rec["reply"] or "空回复")[-300:]
    except FileNotFoundError as e:
        rec["dispatchStarted"] = False
        rec["error"] = "CLI or working directory missing"
    except subprocess.TimeoutExpired as e:
        rec["error"] = f"超时 {timeout}s"
        raw = e.stdout or ""
        if isinstance(raw, bytes):
            raw = raw.decode(errors="ignore")
        rec["reply"] = extract(member, raw)
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    rec["duration_s"] = round(time.time() - t0, 1)
    return _persist(rec)

def _persist(rec):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(os.path.join(EVID, "results", rec["id"] + ".json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)
    return rec

def parse_mentions(text):
    parts = re.split(r"@([\w\-]+)\s*", text)
    out = []
    for i in range(1, len(parts) - 1, 2):
        if parts[i].lower() in MEMBERS or parts[i].lower() in ALIASES:
            out.append((canon(parts[i]), parts[i + 1].strip()))
    return out

def group(text, mode="sequential", members=None, *, scope=None):
    # An isolated caller may bracket each sequential member with a one-use
    # endpoint. Keep the original CLI builder, dispatch checks and persistence.
    if scope is not None and mode != "sequential":
        raise ValueError("bounded group requires sequential mode")
    jobs = parse_mentions(text)
    if not jobs and members:
        jobs = [(canon(m), text) for m in members]
    if not jobs:
        raise SystemExit("群聊消息里没有可识别的 @成员, 也没给 --members")
    t0 = time.time()
    if mode == "parallel":
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as ex:
            recs = list(ex.map(lambda j: ask(j[0], j[1], kind="group-parallel"), jobs))
    elif scope is not None:
        recs = []
        for m, q in jobs:
            with scope(m, q) as local:
                if set(local) != {"model", "funding"}:
                    raise ValueError("invalid local attribution")
                recs.append(ask(m, q, kind="group-sequential", extra=local))
    else:
        recs = [ask(m, q, kind="group-sequential") for m, q in jobs]
    return {"mode": mode, "wall_s": round(time.time() - t0, 1),
            "sum_duration_s": round(sum(r["duration_s"] or 0 for r in recs), 1), "results": recs}

def handoff(frm, to, task):
    a1 = ask(frm, f"任务:{task}\n只给成果本身, 简短, 不要用工具。", kind="handoff-draft")
    b = ask(to, f"审查下面这份交接稿, 只指出问题和改法, 简短, 不要用工具:\n---\n{a1['reply']}\n---",
            kind="handoff-review", extra={"handoff_from": canon(frm)})
    a2 = ask(frm, f"你之前的稿:\n{a1['reply']}\n审查意见:\n{b['reply']}\n按审查意见给出修订稿, 只给修订稿本身, 不要用工具。",
             kind="handoff-revise", extra={"handoff_review_by": canon(to)})
    return {"chain": [a1, b, a2], "ok": all(r["ok"] for r in (a1, b, a2))}

TEMPLATES = {
 "daily": "【日报 {date}】\n今日完成:{done}\n进行中:{doing}\n卡点:{blocked}\n明日:{tomorrow}",
 "handoff": "【交接 {from_}→{to}】\n背景:{bg}\n已做:{done}\n待办:{todo}\n验收:{accept}",
 "review": "【审查请求】\n对象:{target}\n请查:{focus}\n标准:{standard}\n请只回:问题清单+改法。",
 "broadcast": "【群聊广播】{text}\n请各位只回一句确认收到并报当前状态。",
}

def load_log():
    if not os.path.exists(LOG):
        return []
    return [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()]

def daily(out=None):
    rows = load_log()
    today = datetime.now(CST).strftime("%Y-%m-%d")
    rows = [r for r in rows if r["ts"].startswith(today)] or rows
    lines = [f"# CrewVela 日报 {today}", "", f"真会话记录 {len(rows)} 条, 通 {sum(r['ok'] for r in rows)}, 不通 {sum(not r['ok'] for r in rows)}", ""]
    for m in MEMBERS:
        rs = [r for r in rows if r["member"] == m]
        if rs:
            lines.append(f"- {MEMBERS[m][0]}({m}): {len(rs)} 次, 通 {sum(r['ok'] for r in rs)}, 平均 {round(sum(r['duration_s'] or 0 for r in rs)/len(rs),1)}s, 资金:{MEMBERS[m][1]}")
    lines += ["", "## 明细"]
    for r in rows:
        lines.append(f"- {r['ts'][11:19]} [{r['kind']}] {r['member_zh']} {'通' if r['ok'] else '不通'} {r['duration_s']}s 回复:{(r['reply'] or r['error'])[:80]!r}")
    text = "\n".join(lines) + "\n"
    out = out or os.path.join(EVID, f"daily-{today}.md")
    open(out, "w", encoding="utf-8").write(text)
    return out, text

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("members")
    a = sub.add_parser("ask"); a.add_argument("--member", required=True); a.add_argument("--message", required=True)
    g = sub.add_parser("group"); g.add_argument("--message", required=True)
    g.add_argument("--mode", choices=["sequential", "parallel"], default="sequential")
    g.add_argument("--members")
    h = sub.add_parser("handoff"); h.add_argument("--from", dest="frm", required=True)
    h.add_argument("--to", required=True); h.add_argument("--message", required=True)
    t = sub.add_parser("template"); t.add_argument("--name", choices=list(TEMPLATES), required=True)
    t.add_argument("--vars", default=""); t.add_argument("--send-to")
    d = sub.add_parser("daily"); d.add_argument("--out")
    s = sub.add_parser("search"); s.add_argument("--keyword", required=True)
    args = ap.parse_args()
    if args.cmd == "members":
        for k, (zh, funding, build, _envfn, _timeout) in MEMBERS.items():
            executable = build("")[0]
            present = bool(shutil.which(executable, path=PATH))
            state = "找到 CLI" if present else "未找到 CLI"
            print(f"{k:16s} {zh:12s} 配置说明：{funding} · {state}；登录、模型、额度和调用均未验证")
        print("其他未登记成员：未接入；本清单只检查本地命令，不发起模型调用。")
    elif args.cmd == "ask":
        print(json.dumps(ask(args.member, args.message), ensure_ascii=False, indent=2))
    elif args.cmd == "group":
        print(json.dumps(group(args.message, args.mode, args.members.split(",") if args.members else None), ensure_ascii=False, indent=2))
    elif args.cmd == "handoff":
        print(json.dumps(handoff(args.frm, args.to, args.message), ensure_ascii=False, indent=2))
    elif args.cmd == "template":
        vs = dict(kv.split("=", 1) for kv in args.vars.split(",") if "=" in kv)
        vs.setdefault("date", datetime.now(CST).strftime("%Y-%m-%d"))
        text = TEMPLATES[args.name].format_map({**{k: f"<{k}>" for k in re.findall(r"\{(\w+)\}", TEMPLATES[args.name])}, **vs})
        print(text)
        if args.send_to:
            print(json.dumps(ask(args.send_to, text + "\n只回一句确认。", kind="template"), ensure_ascii=False, indent=2))
    elif args.cmd == "daily":
        out, text = daily(args.out); print(text); print("落盘:", out)
    elif args.cmd == "search":
        hits = [r for r in load_log() if args.keyword.lower() in json.dumps(r, ensure_ascii=False).lower()]
        print(f"命中 {len(hits)} 条")
        for r in hits:
            print(r["ts"], r["member"], "通" if r["ok"] else "不通", (r["reply"] or r["error"])[:100])

if __name__ == "__main__":
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    if (root / "start.py").is_file() and (root / "manifest.json").is_file():
        sys.exit("安装版请在 V9 的本机群答中选定客户端并核对次数。没有派发。")
    main()
