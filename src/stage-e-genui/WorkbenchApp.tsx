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
import { clearWishDraft } from "./v9/useWishDraft";
import { endStageESession, issueStageESession, probeStageESession, stageERequest, type StageEBody as Body } from "./stageEClient";
import { onWorkbenchEvent } from "./workbenchEvents";
import { commissionedCost, developmentScope, matchesDevelopment } from "./development";
import { StructuredReadPanel } from "./StructuredReadPanel";
import { membersClient } from "./v9/membersClient";
import { discussionClient } from "./v9/discussions";
import { intakeSession, type PersonalIntake } from "./personalIntake";
import { shelfSession, type ProjectShelf } from "./projectShelf";
import { costScope, type CostScope } from "./costs";
import { PendingGoals } from "./pendingGoals";
import { useWorkbenchIntent } from "./useWorkbenchIntent";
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
  const reading = useRef(0);
  const inFlight = useRef<{ changed: boolean } | null>(null);
  const refreshTarget = useRef<string | null>(null);
  const [generation, setGeneration] = useState(0);
  const bookIdentity = useRef<{session:string; granted:boolean}|undefined>(undefined);
  const [canDiscuss, setCanDiscuss] = useState(false);
  const [personalSpace, setPersonalSpace] = useState(false);
  const [privatePaused, setPrivatePaused] = useState(false);
  const [bindIntake] = useState(() => intakeSession(() => token.current));
  const [personalIntake, setPersonalIntake] = useState<PersonalIntake>();
  const [probing, setProbing] = useState(true);
  const [retired, setRetired] = useState(false);
  const [switching, setSwitching] = useState(false);
  const moving = useRef(false);
  const [bindShelf] = useState(() => shelfSession(() => token.current, stageERequest, undefined, active => {
    if (active) ++reading.current;
    moving.current = active;
    setSwitching(active);
  }));
  const [projectShelf, setProjectShelf] = useState<ProjectShelf>();
  const discussions = useMemo(() => discussionClient(() => token.current, pendingGoals), [pendingGoals]);
  const [connection, setConnection] = useState<ConnectionState>("disconnected");
  const [note, setNote] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [workspaces, setWorkspaces] = useState<WorkbenchFacts["workspaces"]>([]);
  const [view, setView] = useState<WorkbenchView | null>(null);
  const goalId = view?.id ?? null;
  const [readAt, setReadAt] = useState<number | null>(null);
  const [sse, setSse] = useState({ state: "未订阅", updates: 0 });
  const [local, setLocal] = useLocalState();
  const [useV9, setUseV9] = useState(() => new URLSearchParams(location.search).get("ui") !== "standard");
  const [development, setDevelopment] = useState<import("./v9/shellProps").MuseV9ShellProps["development"]>();
  const [inventorySize, setInventorySize] = useState(0);
  const [budget, setBudget] = useState<CostScope | undefined>();
  const [trialNoSigner, setTrialNoSigner] = useState(false);
  const [reviewObjective, setReviewObjective] = useState("");
  const [reviewQuestions, setReviewQuestions] = useState(false);
  const [handoverObjective, setHandoverObjective] = useState("");
  const [remainingObjectives, setRemaining] = useState<string[] | undefined>();
  const [duplicateObjective, setDuplicateObjective] = useState("");
  const [discussionView,setDiscussionView]=useState<string>();
  const members = useMemo(() => membersClient(() => token.current,discussionView), [discussionView]);
  const [approved, setApproved] = useState("");
  const previous = useRef<ResolvedNode | null>(null);
  const goalRef = useRef<string | null>(null);
  goalRef.current = goalId;
  const applyListing = useCallback((body: Body | null) => {
    const validPersonal = body?.personalSpace === undefined ||
      (body.personalSpace === "discussion-only" && typeof body.deliberations === "boolean" &&
       Array.isArray(body.workspaces) && body.workspaces.length === 0 &&
       Object.keys(body).every(k => ["personalSpace", "workspaces", "session", "deliberations", "projectShelf"].includes(k)));
    const scope = validPersonal ? developmentScope(body?.development) : null;
    if (scope === null) {
      setView(null);
      refreshTarget.current = null;
      setConnection("rejected");
      setNote("无法核对本项目的研发授权，请重新连接。");
      body = null;
    }
    if (body && typeof body.session === "string") {
      const granted = body.deliberations === true;
      const previousBook = bookIdentity.current;
      if (previousBook && (body.session !== previousBook.session || (previousBook.granted && !granted))) {
        clearWishDraft();
        setGeneration(n => n+1);
      }
      bookIdentity.current = {session:body.session,granted};
    }
    setWorkspaces(body?.workspaces ?? []);
    setApproved(String(body?.approvedObjective ?? ""));
    setDuplicateObjective(String(body?.duplicateObjective ?? ""));
    setReviewObjective(String(body?.reviewObjective ?? ""));
    setReviewQuestions(body?.reviewQuestions === true && !!body.reviewObjective &&
                       body.reviewObjective === body.duplicateObjective);
    setHandoverObjective(String(body?.handoverObjective ?? ""));
    setRemaining(Array.isArray(body?.remainingObjectives)
      ? body.remainingObjectives.filter((name): name is string => typeof name === "string") : undefined);
    setBudget(body?.costComparison === true ? costScope(body.costScope) : undefined);
    setTrialNoSigner(body?.trialNoSigner === true);
    setCanDiscuss(body?.deliberations === true);
    setPersonalSpace(body?.personalSpace === "discussion-only");
    setDiscussionView(body?.personalSpace==="discussion-only" && typeof body.session==="string" ? body.session : undefined);
    setPrivatePaused(body?.personalSpace === "discussion-only" && body.deliberations !== true);
    setPersonalIntake(bindIntake(body?.personalIntake, scope));
    setProjectShelf(bindShelf(body?.projectShelf, body?.personalSpace === "discussion-only" && body.deliberations === true, scope));
    setDevelopment(scope ?? undefined);
    setInventorySize(Number(body?.inventorySize ?? 0));
    return scope;
  }, [bindIntake, bindShelf]);

  const readWorkspace = useCallback(async (request: number, id: string | null): Promise<V9IntentResult> => {
    const outdated = { status: "failed" as const, message: "页面已切换，本次读取已停止。" };
    // 密钥只在内存；刷新后可用同源会话 cookie 继续只读（请求不带 Authorization）。
    const l = await req("/api/stage-e/workspaces", token.current);
    if (request !== reading.current) return outdated;
    if (l.status === null && personalSpace && !id) {
      // A local server outage is not a logout. Keep the personal shell, hide
      // private contents and retry only its listing, never the submitted action.
      setView(null);
      setPrivatePaused(true);
      setCanDiscuss(false);
      setConnection("unreachable");
      setNote("工作台暂时不可达，正在重新核对权限。");
      return {status:"unknown",message:"暂时未能核对个人空间。"};
    }
    if (l.status !== 200) {
      if (personalSpace) {clearWishDraft(); setGeneration(n=>n+1);}
      setView(null); applyListing(null);
      refreshTarget.current = null;
      if (l.body?.grantStopped) {
        clearWishDraft();
        token.current = "";
        setGeneration(n => n+1);
      }
      setConnection(l.status === null ? "unreachable" : "rejected");
      setNote(l.status === null ? "请确认 Stage E 工作台服务正在运行。" :
        l.body?.grantStopped ? "本次研发授权已停止，已关闭项目内容。" : "连接密钥不匹配或来源不被接受。");
      return l.status === null
        ? { status: "unknown", message: "服务没有回应，结果未知。" }
        : { status: "failed", message: "连接被拒绝。" };
    }
    const scope = applyListing(l.body);
    if (scope === null) return { status: "failed", message: "无法核对本项目的研发授权。" };
    setConnection("connected"); setNote("");
    if (id) {
      const d = await req("/api/stage-e/workspaces/" + encodeURIComponent(id), token.current);
      if (request !== reading.current) return outdated;
      if (d.status === 403 || d.status === 404 || (d.status === 200 && (d.body?.id !== id ||
          !matchesDevelopment(scope, d.body as WorkbenchView)))) {
        refreshTarget.current = null;
        setView(null);
        return { status: "failed", message: "无法读取当前任务，请返回列表重新选择。" };
      }
      if (d.status !== 200) {
        setView(null);
        return d.status === null
          ? { status: "unknown", message: "打开现场时连接中断。" }
          : { status: "failed", message: "这个现场没打开：" + (d.body?.error ?? d.status) };
      }
      const detail = d.body as WorkbenchView;
      setView(scope?.commissioned ? { ...detail, costLabel: commissionedCost } : detail);
    } else setView(null);
    setReadAt(Date.now());
    return { status: "confirmed", message: id ? "现场已打开。" : "已刷新。" };
  }, [applyListing,personalSpace]);

  // 目标在发起读取时即确定。React 提交可能晚于推送，不能让上一帧的目标覆盖本次选择。
  const refresh = useCallback(async function refresh(id = refreshTarget.current): Promise<V9IntentResult> {
    const request = ++reading.current;
    // 在任务间切换时保留标有原任务名的进度，避免第一击后列表跳动、第二击落空。
    if (id === null) setView(null);
    refreshTarget.current = id;
    const active = { changed: false };
    inFlight.current = active;
    try {
      const result = await readWorkspace(request, id);
      // 同一轮读取期间的多次推送只补读一次。切换、关闭及授权变化会抢占旧读取。
      if (request === reading.current && active.changed &&
          (result.status === "confirmed" || (id && refreshTarget.current === id))) void refresh(id);
      return result;
    } finally {
      if (inFlight.current === active) inFlight.current = null;
    }
  }, [readWorkspace]);

  const recheckPersonal=useCallback(()=>{
    if (personalSpace && !retired && !moving.current && !inFlight.current &&
        (connection==="connected" || connection==="unreachable")) void refresh(null);
  },[connection,personalSpace,refresh,retired]);

  // The personal SSE deliberately terminates on a grant withdrawal. Check only
  // the ordinary owner listing until it grants this session access again. Never
  // reload drafts, reopen a project, or poll a retired or rejected session here.
  useEffect(() => {
    if (!privatePaused || !personalSpace || (connection!=="connected" && connection!=="unreachable") || retired) return;
    const check=()=>{
      if (!document.hidden && navigator.onLine && !moving.current && !inFlight.current)
        void refresh(null);
    };
    const timer=window.setInterval(check,10000);
    document.addEventListener("visibilitychange",check);
    window.addEventListener("online",check);
    return ()=>{
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange",check);
      window.removeEventListener("online",check);
    };
  },[connection,personalSpace,privatePaused,refresh,retired]);

  useEffect(() => {
    if (connection !== "connected" || retired || privatePaused) return;
    const sync = () => {
      if (moving.current) return;
      if (inFlight.current) inFlight.current.changed = true;
      else void refresh();
    };
    let connectedOnce = false;
    let timer: number | undefined;
    let fallback: number | undefined;
    const stopFallback = () => { window.clearInterval(fallback); fallback = undefined; };
    const leave = onWorkbenchEvent(signal => {
      switch (signal) {
        case "retired":
          stopFallback();
          ++reading.current;
          window.clearTimeout(timer);
          setRetired(true);
          break;
        case "authorization":
          stopFallback();
          if (personalSpace) setPrivatePaused(true);
          clearWishDraft();
          setGeneration(n => n+1);
          setCanDiscuss(false);
          void refresh(null);
          break;
        case "discussions":
          // An explicit permission transition may be followed immediately by a
          // regrant. A later listing alone can miss the withdrawal in between.
          if (bookIdentity.current?.granted) {
            clearWishDraft();
            bookIdentity.current = {...bookIdentity.current,granted:false};
            setGeneration(n => n+1);
          }
          setCanDiscuss(false);
          void refresh();
          break;
        case "notes":
          discussions.invalidate("notes");
          break;
        case "hello":
          stopFallback();
          setSse(s => ({ ...s, state: "已订阅实时推送" }));
          if (connectedOnce) { discussions.invalidate(); sync(); }
          connectedOnce = true;
          break;
        case "change":
          setSse(s => ({ state: "已订阅实时推送", updates: s.updates + 1 }));
          if (timer === undefined) timer = window.setTimeout(() => { timer = undefined; sync(); }, 300);
          break;
        default:
          setCanDiscuss(false);
          connectedOnce = true;
          if (fallback === undefined) fallback = window.setInterval(() => {
            if (!document.hidden && navigator.onLine) sync();
          }, 20000);
          setSse(s => ({ ...s, state: signal === "closed"
            ? "实时推送中断，20 秒后自动重连" : "实时推送中断，正在重连" }));
      }
    },!!personalSpace);
    return () => { leave(); window.clearTimeout(timer); stopFallback(); };
  }, [connection, refresh, discussions, retired, personalSpace, privatePaused]);

  useEffect(() => {
    if (!retired || switching) return;
    // The old tab receives no credentials for the next workspace. Clear local
    // projections without issuing a logout against an already retired server.
    clearWishDraft();
    setGeneration(n => n+1);
    token.current = "";
    pendingGoals.clear();
    refreshTarget.current = null;
    setView(null);
    setConnection("disconnected");
    applyListing(null);
  }, [retired, switching, pendingGoals, applyListing]);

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

  const { onIntent, busy, outcome, verifyText, setVerifyText } = useWorkbenchIntent({
    facts, view, local, setLocal, refresh, token, reading, refreshTarget, goalRef, connection,
    pendingGoals, development, personalSpace, approved, duplicateObjective, handoverObjective, budget, remainingObjectives,
  });

  // 连接成功后用密钥换取同源会话 cookie；之后刷新页面可免再次输入密钥。会话签发失败不影响本次 Bearer 连接。
  const disconnectSession = async () => {
    ++reading.current;
    clearWishDraft();
    setGeneration(n => n+1);
    token.current = "";
    pendingGoals.clear();
    setConnection("disconnected");
    setNote("");
    applyListing(null);
    refreshTarget.current = null;
    setView(null);
    await endStageESession();
  };
  const connectWithKey = async (key: string) => {
    ++reading.current;
    setPersonalIntake(bindIntake());
    setProjectShelf(bindShelf());
    token.current = key;
    if (key) await issueStageESession(key);
    if (token.current === key) await refresh(null);
  };
  const connect = async () => { const key = keyDraft.trim(); setKeyDraft(""); await connectWithKey(key); };
  // 只读联调入口：地址栏带 goal=<id> 时，连接成功后打开该现场。不改变 V9 界面。
  const restored = useRef(false);
  const wantedGoal = useRef(new URLSearchParams(location.search).get("goal"));
  useEffect(() => {
    if (connection !== "connected") { restored.current = false; return; }
    if (restored.current || goalRef.current) return;
    restored.current = true;
    const focus = projectShelf?.mode === "project" ? projectShelf.focusGoal : undefined;
    const id = focus || wantedGoal.current || ((inventorySize || development) && workspaces.length === 1 ? workspaces[0].id : null);
    if (!id) return;
    wantedGoal.current = null;
    void onIntent("goal.open:" + id);
  }, [connection, onIntent, inventorySize, development, workspaces, projectShelf]);

  // 同源会话复用：内存里没有密钥时，先尝试用浏览器已有的同源会话 cookie 读取（不带 Authorization）。
  useEffect(() => {
    let alive = true;
    void probeStageESession().then((r) => {
      if (!alive) return;
      setProbing(false);
      if (token.current || r.status !== 200) return;
      setConnection("connected"); setNote(""); applyListing(r.body); setReadAt(Date.now());
    });
    return () => { alive = false; };
  }, [applyListing]);

  if (retired || probing) return <main className="genui-workspace"><p role="status">
    {probing ? "正在连接本机工作台…" : switching ? "正在打开工作区…" :
      "此工作区已关闭。请回到发起切换的窗口，或在本机终端重新打开应用。"}
  </p></main>;
  if (useV9 || personalSpace) {
    return <MuseV9Shell key={generation} discussionView={discussionView} recheckPersonal={recheckPersonal} projectShelf={connection === "connected" ? projectShelf : undefined} personalIntake={connection === "connected" ? personalIntake : undefined} personalSpace={personalSpace} development={development} discussions={canDiscuss && connection === "connected" ? discussions : undefined} members={inventorySize || development || personalSpace ? members : undefined} costScope={budget} trialNoSigner={trialNoSigner} handoverObjective={handoverObjective} reviewObjective={reviewObjective} reviewQuestions={reviewQuestions} remainingObjectives={remainingObjectives} duplicateObjective={duplicateObjective} inventorySize={inventorySize} approved={approved} facts={facts} view={view} onIntent={onIntent} onConnect={connectWithKey} onDisconnect={disconnectSession} onExitV9={personalSpace ? undefined : () => { setUseV9(false); const u = new URL(location.href); u.searchParams.set("ui", "standard"); history.replaceState(null, "", u); }} />;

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
