// Stage E 集成 · 统一工作台界面：连接 Stage E 工作台服务，经 SSE 实时接收状态变化，
// 用服务端按真实工作状态确定性生成的 stage-e.genui/1 声明，经第 4 路 buildSurface 严格校验后渲染；被拒绝则回退并说明原因。
// 诚实边界：尚未接入真实线上大模型实时生成界面声明；当前声明来自本地确定性生成器，只证明协议通道可用。
// 若服务端不是 Stage E 工作台（/api/stage-e/health 不可用），退回第 4 路既有 /api/goal-control 模式。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { GenerativeWorkspace } from "./GenerativeWorkspace";
import { buildSurface, type EngineResult } from "./engine";
import { validateSurface } from "./validate";
import { resolveSurface } from "./resolve";
import { reconcile } from "./incremental";
import { GenNode, useLocalState } from "./renderer";
import { projectWorkbenchFacts, projectWorkbenchSurface, type WorkbenchFacts, type WorkbenchView } from "./workbenchFacts";
import type { ConnectionState } from "./facts";
import type { ResolvedNode } from "./resolve";
import type { Surface } from "./protocol";
import { MuseV9Shell, type V9IntentResult } from "./v9";
import { endStageESession, issueStageESession, probeStageESession, stageEEventsUrl, stageERequest, type StageEBody as Body, type StageERes as Res } from "./stageEClient";
import { StructuredReadPanel } from "./StructuredReadPanel";
import { PendingGoals } from "./pendingGoals";
import "./genui.css";

const req = stageERequest;

export function StageEEntry({ embedded = false }: { embedded?: boolean } = {}) {
  const [mode, setMode] = useState<"detect" | "workbench" | "goal-control">("detect");
  useEffect(() => {
    // 挂在主应用（goal_web）内时，Stage E 路由由同一 goal_web 提供；服务不可用时如实显示，不退回另一套界面。
    if (embedded) { setMode("workbench"); return; }
    const forced = new URLSearchParams(location.search).get("mode");
    // ui=v9 只选界面，不绕过健康检查：服务死了如实走 goal-control，不进 V9 看空壳。
    if (forced === "goal-control") { setMode("goal-control"); return; }
    fetch("/api/stage-e/health", { cache: "no-store" }).then((r) => r.json()).then((j) => setMode(j?.service === "stage-e-workbench" ? "workbench" : "goal-control")).catch(() => setMode("goal-control"));
  }, []);
  if (mode === "detect") return <main className="genui-workspace"><p role="status">正在识别本机服务…</p></main>;
  return mode === "workbench" ? <WorkbenchApp /> : <GenerativeWorkspace pollMs={0} />;
}

export function WorkbenchApp() {
  const token = useRef("");
  // 只在本次连接中保留未确认的提交，确认后同文再提交也是新目标。
  const [pendingGoals] = useState(() => new PendingGoals());
  const [connection, setConnection] = useState<ConnectionState>("disconnected");
  const [note, setNote] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [workspaces, setWorkspaces] = useState<WorkbenchFacts["workspaces"]>([]);
  const [goalId, setGoalId] = useState<string | null>(null);
  const [view, setView] = useState<WorkbenchView | null>(null);
  const [readAt, setReadAt] = useState<number | null>(null);
  const [sse, setSse] = useState({ state: "未订阅", updates: 0 });
  const [outcome, setOutcome] = useState<{ state: string; message: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [verifyText, setVerifyText] = useState("");
  const [local, setLocal] = useLocalState();
  const [useV9, setUseV9] = useState(() => new URLSearchParams(location.search).get("ui") !== "standard");
  const previous = useRef<ResolvedNode | null>(null);
  const goalRef = useRef<string | null>(null);
  goalRef.current = goalId;

  const refresh = useCallback(async (id: string | null = goalRef.current): Promise<V9IntentResult> => {
    // 密钥只在内存；刷新后可用同源会话 cookie 继续只读（请求不带 Authorization）。
    const l = await req("/api/stage-e/workspaces", token.current);
    if (l.status !== 200) {
      setConnection(l.status === null ? "unreachable" : "rejected");
      setNote(l.status === null ? "请确认 Stage E 工作台服务正在运行。" : "连接密钥不匹配或来源不被接受。");
      return l.status === null
        ? { status: "unknown", message: "服务没有回应，结果未知。" }
        : { status: "failed", message: "连接被拒绝。" };
    }
    setConnection("connected"); setNote(""); setWorkspaces(l.body?.workspaces ?? []);
    if (id) {
      const d = await req("/api/stage-e/workspaces/" + encodeURIComponent(id), token.current);
      if (d.status !== 200) {
        return d.status === null
          ? { status: "unknown", message: "打开现场时连接中断。" }
          : { status: "failed", message: "这个现场没打开：" + (d.body?.error ?? d.status) };
      }
      setView(d.body as unknown as WorkbenchView);
    } else setView(null);
    setReadAt(Date.now());
    return { status: "confirmed", message: id ? "现场已打开。" : "已刷新。" };
  }, []);

  useEffect(() => {
    if (connection !== "connected") return;
    const es = new EventSource(stageEEventsUrl(token.current));
    es.addEventListener("hello", () => setSse((s) => ({ ...s, state: "已订阅实时推送" })));
    es.addEventListener("change", (e) => {
      setSse((s) => ({ state: "已订阅实时推送", updates: s.updates + 1 }));
      try { const rec = JSON.parse((e as MessageEvent).data); if (!goalRef.current || rec.goalId === goalRef.current) void refresh(); } catch { void refresh(); }
    });
    es.onerror = () => setSse((s) => ({ ...s, state: "实时推送中断，正在重连" }));
    return () => es.close();
  }, [connection, refresh]);

  const facts = useMemo(() => projectWorkbenchFacts({ connection, note, workspaces, view, goalId, readAt, sse }), [connection, note, workspaces, view, goalId, readAt, sse]);

  const result: EngineResult & { declReason: string; declAccepted: boolean } = useMemo(() => {
    const decl = view?.declaration;
    if (decl && facts.kernel) {
      const v = validateSurface(decl, { facts, actionIds: new Set(facts.actions.map((a) => a.id)) });
      if (v.ok) {
        const resolved = resolveSurface(v.surface, facts, local);
        const { tree, diff } = reconcile(previous.current, resolved.tree);
        previous.current = tree;
        return { tree, diff, source: v.surface.origin, rejected: [], warnings: v.warnings, missingFacts: resolved.missingFacts, unavailableActions: resolved.unavailableActions, declReason: "", declAccepted: true };
      }
      const issues = (v as { issues: { message: string }[] }).issues;
      const fb = buildSurfaceFromProjection(facts, previous.current, local);
      previous.current = fb.tree;
      return { ...fb, declAccepted: false, rejected: issues as EngineResult["rejected"], declReason: issues.map((i) => i.message).slice(0, 3).join("；") };
    }
    const fb = buildSurfaceFromProjection(facts, previous.current, local);
    previous.current = fb.tree;
    return { ...fb, declReason: "", declAccepted: false };
  }, [facts, view, local]);

  const onIntent = useCallback(async (actionId: string, submitted?: string): Promise<V9IntentResult> => {
    const targeted = /^(goal\.(?:pause|resume|replan)|decision\.(?:approve|reject|answer)):/.exec(actionId);
    const a = facts.actions.find((x) => x.id === actionId)
      ?? (actionId.startsWith("goal.open:") ? { id: actionId, enabled: true, kind: "read" as const, label: "打开", effect: "查看这个目标的工作现场。" } : undefined)
      ?? (actionId === "goal.submit" ? { id: actionId, enabled: true, kind: "goal-intent" as const, label: "交给工作台", effect: "提交目标。" } : undefined)
      ?? (targeted ? { id: actionId, enabled: true, kind: "owner-command" as const, label: "操作", effect: "向后端提交这项操作。" } : undefined);
    if (!a) { setOutcome({ state: "refused", message: "当前工作状态没有这个可执行动作。" }); return { status: "failed", message: "当前工作状态没有这个可执行动作。" }; }
    if (!a.enabled) { setOutcome({ state: "refused", message: a.reason ?? "当前不可用" }); return { status: "failed", message: a.reason ?? "当前不可用" }; }
    if (a.confirm && !window.confirm(a.confirm)) { setOutcome({ state: "refused", message: "你取消了，未执行。" }); return { status: "failed", message: "你取消了，未执行。" }; }
    if (a.kind === "local") { setGoalId(null); setView(null); void refresh(null); return { status: "confirmed", message: "已返回。" }; }
    if (actionId === "workspace.verify" && goalRef.current) {
      const r = await req("/api/stage-e/workspaces/" + goalRef.current + "/verify", token.current, {});
      const b = (r.body ?? {}) as Record<string, unknown>;
      setVerifyText(JSON.stringify({ task_passed: b.task_passed, integrity_passed: b.integrity_passed, overall: b.overall,
        taskVerdict: b.taskVerdict, integrityVerdict: b.integrityVerdict, verdict: b.verdict, failing: b.failing, workbench: b.workbench }, null, 1));
      return r.status === 200 ? { status: "confirmed", message: "核验已返回。" } : r.status === null ? { status: "unknown", message: "核验时连接中断。" } : { status: "failed", message: "核验没跑通。" };
    }
    if (a.kind === "read") {
      if (actionId.startsWith("goal.open:")) {
        const id = actionId.slice(10);
        const r = await refresh(id);
        if (r.status === "confirmed") setGoalId(id);
        return r;
      }
      return refresh();
    }
    const body = (a.request ?? {}) as Record<string, unknown>;
    setBusy(actionId);
    try {
      let r: Res;
      if (actionId === "goal.submit") {
        const text = String(submitted ?? local["draft.goal"] ?? "").trim();
        if (!text) { setOutcome({ state: "refused", message: "先写下目标再提交。" }); return { status: "failed", message: "先写下目标再提交。" }; }
        const { requestId, release } = await pendingGoals.claim(text);
        r = await req("/api/stage-e/goals", token.current, { text, requestId });
        if (r.status === 200 && typeof r.body?.id === "string" && r.body.id) {
          release();
          setGoalId(r.body.id);
          setLocal("draft.goal", "");
        } else if (r.status === null || r.status === 200 || r.status === 408 || r.status === 409 || r.status >= 500) {
          const message = "提交结果尚未确认，可用原文重试。";
          setOutcome({ state: "unknown", message });
          return { status: "unknown", message };
        } else {
          release();
        }
      } else if (body.op === "reconcile") {
        const evidence = String(local["reconcile.evidence:" + String(body.unitId)] ?? "").trim();
        if (!evidence) { setOutcome({ state: "refused", message: "请先写明核对依据再提交。" }); return { status: "failed", message: "请先写明核对依据再提交。" }; }
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/reconcile", token.current, { unitId: body.unitId, outcome: body.outcome, evidence });
      } else if (targeted && actionId.startsWith("goal.") && !facts.actions.some((x) => x.id === actionId)) {
        const [verb, goal] = actionId.split(":");
        const action = verb.slice("goal.".length);
        r = await req("/api/stage-e/workspaces/" + encodeURIComponent(goal) + "/action", token.current, { action });
      } else if (targeted && actionId.startsWith("decision.") && !facts.actions.some((x) => x.id === actionId)) {
        const [verb, decisionId] = actionId.split(":");
        const action = verb.slice("decision.".length);
        const payload: Record<string, unknown> = { action, decisionId };
        if (action === "answer") {
          const ans = String(submitted ?? "").trim();
          if (!ans) { setOutcome({ state: "refused", message: "先填写回复再提交。" }); return { status: "failed", message: "先填写回复再提交。" }; }
          payload.text = ans;
        }
        if (!goalRef.current) return { status: "failed", message: "还没有打开现场。" };
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/action", token.current, payload);
      } else if (body.op === "handoff") {
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/handoff", token.current, {});
      } else {
        const payload: Record<string, unknown> = { action: body.action, decisionId: body.decisionId };
        if (body.action === "answer") {
          const ans = String(submitted ?? local["answer:" + body.decisionId] ?? "").trim();
          if (!ans) { setOutcome({ state: "refused", message: "先填写回复再提交。" }); return { status: "failed", message: "先填写回复再提交。" }; }
          payload.text = ans;
        }
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/action", token.current, payload);
      }
      if (r.status === 200) setOutcome({ state: "confirmed", message: "「" + a.label + "」已由服务端确认。" + (body.op === "handoff" && r.body?.continuity?.lastHandoffLabel ? r.body.continuity.lastHandoffLabel : "") });
      else if (r.status === null) setOutcome({ state: "unknown", message: "「" + a.label + "」结果未知：连接中断。请刷新核对。" });
      else setOutcome({ state: "refused", message: "「" + a.label + "」没有执行：" + (r.body?.error ?? r.status) });
      await refresh(r.body?.id ?? goalRef.current);
      if (r.status === 200) return { status: "confirmed", message: "服务端已确认。" };
      if (r.status === null) return { status: "unknown", message: "连接中断，服务端是否收到未知。" };
      return { status: "failed", message: String(r.body?.error ?? r.status) };
    } finally { setBusy(null); }
  }, [facts, local, refresh, setLocal, pendingGoals]);

  // 连接成功后用密钥换取同源会话 cookie；之后刷新页面可免再次输入密钥。会话签发失败不影响本次 Bearer 连接。
  const disconnectSession = async () => {
    token.current = "";
    pendingGoals.clear();
    await endStageESession();
    setConnection("disconnected");
    setNote("");
    setWorkspaces([]);
    setGoalId(null);
    setView(null);
  };
  const connectWithKey = async (key: string) => {
    token.current = key;
    const r = await refresh(null);
    if (r.status === "confirmed" && key) void issueStageESession(key);
  };
  const connect = async () => { const key = keyDraft.trim(); setKeyDraft(""); await connectWithKey(key); };
  // 只读联调入口：地址栏带 goal=<id> 时，连接成功后打开该现场。不改变 V9 界面。
  const wantedGoal = useRef(new URLSearchParams(location.search).get("goal"));
  useEffect(() => {
    const id = wantedGoal.current;
    if (!id || connection !== "connected" || goalRef.current) return;
    wantedGoal.current = null;
    void onIntent("goal.open:" + id);
  }, [connection, onIntent]);

  // 同源会话复用：内存里没有密钥时，先尝试用浏览器已有的同源会话 cookie 读取（不带 Authorization）。
  useEffect(() => {
    let alive = true;
    void probeStageESession().then((r) => {
      if (!alive || token.current || r.status !== 200) return;
      setConnection("connected"); setNote(""); setWorkspaces(r.body?.workspaces ?? []); setReadAt(Date.now());
    });
    return () => { alive = false; };
  }, []);

  if (useV9) {
    return <MuseV9Shell facts={facts} view={view} onIntent={onIntent} onConnect={connectWithKey} onDisconnect={disconnectSession} onExitV9={() => { setUseV9(false); const u = new URL(location.href); u.searchParams.set("ui", "standard"); history.replaceState(null, "", u); }} />;

  }

  return <main className="genui-workspace" data-connection={connection} data-surface-source={result.source} data-mode="stage-e-workbench" data-status={view?.status ?? ""}>
    <header className="g-top">
      <div className="g-top-brand">
        <strong>Muse 工作台</strong>
      </div>
      <button type="button" className="g-btn g-btn-ghost" onClick={() => { setUseV9(true); const u = new URL(location.href); u.searchParams.delete("ui"); history.replaceState(null, "", u); }}>回到 V9</button>
      {connection === "connected" ? (
        <span className={"g-live-pill " + (sse.state.includes("中断") ? "g-live-warn" : "g-live-ok")} data-sse={sse.state} aria-live="polite">
          <span className="g-live-dot" aria-hidden="true" />
          <span>{sse.state.includes("中断") ? "重连中" : "在线"}</span>
        </span>
      ) : null}
    </header>
    {connection !== "connected" ? <form className="g-connect" onSubmit={(e) => { e.preventDefault(); void connect(); }}>
      <label htmlFor="g-key">连接工作台</label>
      <div className="g-connect-row">
        <input id="g-key" type="password" autoComplete="off" placeholder="输入连接密钥" value={keyDraft} onChange={(e) => setKeyDraft(e.currentTarget.value)} />
        <button type="submit" className="g-btn g-btn-primary">连接</button>
      </div>
    </form> : null}
    {result.rejected.length ? <div role="alert" className="g-notice g-notice-warn">部分内容未能按自定义格式展示，已切换为标准视图。</div> : null}
    {outcome ? <p role="status" aria-live="polite" className={"g-outcome g-outcome-" + outcome.state}>{outcome.message}</p> : null}
    {result.tree ? <GenNode node={result.tree} env={{ local, setLocal, onIntent: (id) => void onIntent(id), busy }} /> : <p role="alert">暂时无法显示内容，请刷新重试。</p>}
    {connection === "connected" && goalId && view ? <StructuredReadPanel goalId={goalId} view={view} getToken={() => token.current} /> : null}
    {verifyText ? <section className="g-verify-card" aria-label="独立核验结果">
      <div className="g-verify-head">
        <strong>核验结果</strong>
        <button type="button" className="g-btn g-btn-ghost g-copy-btn" onClick={() => setVerifyText("")}>收起</button>
      </div>
      <pre className="g-code">{verifyText}</pre>
    </section> : null}
    {connection === "connected" ? (
      <details className="g-tech-drawer">
        <summary>运行与核验信息</summary>
        <div className="g-tech-body">
          <p data-sse={sse.state}>实时通道：{sse.state} · 推送 {sse.updates} 次</p>
          <p>界面来源：{result.declAccepted ? declarationOriginLabel(view) : "标准状态视图"}</p>
          {view && typeof (view as unknown as { task_passed?: unknown }).task_passed === "boolean" ? (() => {
            const vv = view as unknown as { task_passed: boolean; integrity_passed?: boolean; taskVerdictLabel?: string; executionMode?: string; stateVersion?: number; stateDiffLabel?: string };
            return <p className="g-verdicts" data-task-passed={String(vv.task_passed)} data-integrity-passed={String(vv.integrity_passed)} data-execution-mode={vv.executionMode ?? "task_graph"} data-state-version={String(vv.stateVersion ?? 0)}>
              {vv.taskVerdictLabel} · {vv.integrity_passed === true ? "现场完整性通过" : vv.integrity_passed === false ? "现场完整性未通过" : "现场完整性未知"}{vv.stateDiffLabel ? " · " + vv.stateDiffLabel : ""}
            </p>;
          })() : null}
          {readAt ? <p>最近同步：{new Date(readAt).toLocaleTimeString("zh-CN", { hour12: false })} · {facts.revision}</p> : null}
        </div>
      </details>
    ) : null}
  </main>;
}

function declarationOriginLabel(view: WorkbenchView | null): string {
  const p = (view as unknown as { provenance?: { declaration?: { origin?: string; model?: string; fallbackReason?: string } } } | null)?.provenance?.declaration;
  const o = p?.origin ?? "local_deterministic";
  if (o === "model") return "model（真实模型" + (p?.model ? " " + p.model : "") + "；已通过校验）";
  if (o === "protocol_test_harness") return "protocol_test_harness（协议测试桩，非模型；已通过校验）";
  return "fallback（服务端本地确定性生成，非模型；已通过校验" + (p?.fallbackReason ? "，原因 " + p.fallbackReason : "") + "）";
}

function buildSurfaceFromProjection(facts: WorkbenchFacts, previous: ResolvedNode | null, local: Record<string, string | number | boolean | null>): EngineResult {
  const surface = projectWorkbenchSurface(facts) as Surface;
  const v = validateSurface(surface, { facts, actionIds: new Set(facts.actions.map((a) => a.id)) });
  if (!v.ok) return { tree: null, diff: { added: [], changed: [], removed: [], unchanged: 0, reused: 0 }, source: "state-projection", rejected: (v as { issues: EngineResult["rejected"] }).issues, warnings: [], missingFacts: [], unavailableActions: [] };
  const resolved = resolveSurface(v.surface, facts, local);
  const { tree, diff } = reconcile(previous, resolved.tree);
  return { tree, diff, source: "state-projection", rejected: [], warnings: [], missingFacts: resolved.missingFacts, unavailableActions: resolved.unavailableActions };
}

export { buildSurface };
