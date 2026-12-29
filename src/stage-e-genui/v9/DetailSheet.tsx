import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { DiscussionSheet } from "./DiscussionSheet";
import { localOffer } from "./linkedTask";
import { DecisionBody } from "./DecisionBody";
import { DevelopmentDetails, ChangeFiles } from "./DevelopmentDetails";
import { CostReport } from "./CostReport";
import { deliveryStages, pendingExplanation, workLines } from "./orderProgress";
import { OwnerReturn, ReturnTrail } from "./OwnerReturn.tsx";
import { WorkDiscussion } from "./WorkDiscussion";
import { returnAvailable } from "./ownerReturn.ts";
import { LearningRecord } from "./LearningRecord";
import { VersionSourceLine } from "./ProjectVersion";
import { ProjectWorktrees } from "./ProjectWorktrees";
import "./styles/orderProgress.css";

export function DetailSheet({ m }: { m: MuseV9Model }) {
  const detail = m.view && (m.activeSheetTask?.remoteId === m.view.id ||
    m.activeSheetDel?.id === "live-del-" + m.view.id) ? m.view : null;
  const gestureRef = useRef<{ x: number; y: number; top: number } | null>(null);
  const closeSheet = () => {
    m.setMode("idle");
    m.setSheetTarget(null);
  };
  const { used: assigned, scope } = localOffer(m);
  const localOrders = m.approved && !m.development ? {
    scope,
    duplicates: m.duplicateObjective,
    count: m.inventorySize,
    noSigner: m.trialNoSigner,
    load: async (goal: string) => {
      const result = await m.onIntent?.("goal.open:" + goal);
      return !!result && result.status === "confirmed";
    },
    show: (goal: string) => {
      m.setSpace("tasks");
      m.setSheetTarget({kind: "task", id: "live-ws-" + goal});
    },
    label: assigned ? "查看已安排的任务" : "查看能办的事",
    open: () => {
      m.setSheetTarget(null);
      if (assigned) {
        m.setSpace("tasks");
        m.setMode("idle");
      } else {
        m.setMode("input");
      }
    },
  } : undefined;
  return (
    <>
      {/* Full-Screen Sheet (Stage 3) */}
      {m.mode === "sheet" && m.sheetTarget ? (
        <section
          className={"focus-sheet"+(m.adapted.isLiveBackend ? " desk-reading" : "")}
          role="dialog"
          aria-modal="true"
          aria-label="详情"
          onTouchStart={(e) => {
            if (e.target instanceof Element && e.target.closest("input, textarea, select")) {
              gestureRef.current = null;
              return;
            }
            const t0 = e.touches[0];
            const body = e.currentTarget.querySelector(".sheet-body");
            gestureRef.current = { x: t0.clientX, y: t0.clientY, top: body?.scrollTop ?? 0 };
          }}
          onTouchEnd={(e) => {
            const start = gestureRef.current;
            gestureRef.current = null;
            if (!start || e.currentTarget.querySelector("[data-protect-draft]")) return;
            const t0 = e.changedTouches[0];
            const dx = t0.clientX - start.x;
            const dy = t0.clientY - start.y;
            if (dx > 70 && dx > Math.abs(dy)) closeSheet();
            else if (start.top === 0 && dy > 80 && dy > Math.abs(dx)) closeSheet();
          }}
        >
          <div className="sheet-bar" style={m.projectShelf
            ? {display:"grid", gridTemplateColumns:"1fr auto 1fr"} : {justifyContent:"center"}}>
            {m.projectShelf && <button type="button" className="sheet-back" aria-label="返回工作台"
              style={{justifySelf:"start"}} onClick={e => {
                const draft = e.currentTarget.closest(".focus-sheet")?.querySelector("[data-protect-draft]");
                if (draft) {
                  draft.querySelector<HTMLElement>("textarea, input, button:enabled")?.focus();
                  return;
                }
                closeSheet();
              }}>返回</button>}
            <span className="card-compact-metric">
              {m.sheetTarget.kind === "discussion" ? (m.personalSpace ? "个人空间　仅讨论" : "我的想法")
                : m.activeSheetDecision ? "裁决详情" : m.activeSheetTask ? "任务详情" : "成果详情"}
            </span>
          </div>

          <div
            className="sheet-body" key={m.sheetTarget.id}
            onDoubleClick={e => {
              if (e.currentTarget.querySelector("[data-protect-draft]")) return;
              if (e.target instanceof Element && e.target.closest("button, a, input, select, textarea, summary")) return;
              m.setMode("idle");
              m.setSheetTarget(null);
            }}
          >
            {m.sheetTarget.kind === "discussion" && (m.discussions
              ? <DiscussionSheet client={m.discussions} key={m.sheetTarget.id} id={m.sheetTarget.id} close={closeSheet}
                  personalSpace={m.personalSpace} openShelf={m.projectShelf?.mode === "personal" ? m.openShelf : undefined} orders={localOrders}
                  followUps={m.projectShelf?.mode === "personal" ? m.projectShelf.followUps : undefined}
                  inspectOrder={m.inspectOrder} commission={m.commission} delegate={m.delegate}
                  revisit={m.view?.projectDelivery?.verified && m.view.deliverable?.costs ? {
                    goalId: m.view.id, capsule: m.view.capsuleIntegrity,
                    open: months => {
                      m.setSpace("tasks");
                      m.setSheetTarget({kind: "task", id: "live-ws-" + m.view!.id, costMonths: months});
                    },
                  } : undefined} />
              : <p role="status">当前无法查看这份讨论。</p>)}
            {m.activeSheetDecision ? (
              <>
                <div className="sheet-kpi-row">
                  <div className="sheet-kpi">
                    <div className="sheet-kpi-val">{m.activeSheetDecision.selected}</div>
                    <div className="sheet-kpi-lbl">当前倾向</div>
                  </div>
                {m.activeSheetDecision.clauses.length > 0 ? (
                  <div className="sheet-kpi">
                    <div className="sheet-kpi-val">
                      保留 {m.activeSheetDecision.clauses.filter((c) => c.keep).length}/{m.activeSheetDecision.clauses.length}
                    </div>
                    <div className="sheet-kpi-lbl">条款</div>
                  </div>
                ) : null}
                  <div className="sheet-kpi">
                    <div className="sheet-kpi-val">
                      {m.activeSheetDecision.committed ? "已定" : m.activeSheetDecision.held ? "搁置" : "待定"}
                    </div>
                    <div className="sheet-kpi-lbl">状态</div>
                  </div>
                </div>
                <article
                  className="card"
                  onContextMenu={(e) => {
                    e.preventDefault();
                    m.setCardCtx({
                      kind: "decision",
                      id: m.activeSheetDecision.id,
                      title: m.activeSheetDecision.title,
                      sub: m.activeSheetDecision.summary,
                      inSheet: true,
                    });
                  }}
                >
                  {<DecisionBody m={m} dec={m.activeSheetDecision} inSheet={true} />}
                </article>
              </>
            ) : null}

            {m.activeSheetTask && <TaskSummary m={m}/>}

            {m.activeSheetDel ? (
              <>
                <article className="card">
                  <h3 className="card-title">{m.activeSheetDel.title}</h3>
                  {detail?.development?.commissioned && <VersionSourceLine client={m.projectShelf} />}
                  {detail?.projectDelivery?.ownerReturn?.status !== "returned" &&
                    <p className="card-desc">{m.activeSheetDel.summary}</p>}
                  {m.view?.development?.commissioned && m.activeSheetDel.id === "live-del-" + m.view.id &&
                    <DevelopmentDetails change={m.view.development} scope={m.development} />}
                </article>
                {(m.activeSheetDel.sections ?? []).map((section) => (
                  <article key={section.title} className="card">
                    <h3 className="card-title">{section.title}</h3>
                    {section.lines.map((line) => (
                      <p key={line} className="card-desc">{line}</p>
                    ))}
                  </article>
                ))}
              </>
            ) : null}
            {detail?.development?.commissioned && <ReturnTrail key={detail.id} m={m} />}
            {detail?.projectDelivery && <ProjectDelivery key={detail.id + ":" + detail.capsuleIntegrity} m={m} />}
          </div>
          {detail?.development && m.org.enabled && <WorkDiscussion key={detail.id} m={m} goal={detail.id}/>}
        </section>
      ) : null}

    </>
  );
}

function PendingTask({m,goal}:{m:MuseV9Model;goal:string}) {
  const [slow,delay] = useState(false);
  const [reading,wait] = useState(false);
  useEffect(()=>{
    const id=window.setTimeout(()=>delay(true),4000);
    return ()=>window.clearTimeout(id);
  },[]);
  return <>
    <p role="status" className="card-desc">{slow && !reading
      ? "还未读到这张工单的详细记录。可重新读取，或先返回任务列表。"
      : "正在读取这张工单的分工、进度和交付记录…"}</p>
    {slow && m.onIntent && <button type="button" className="btn-touch btn-ghost" disabled={reading} onClick={()=>{
      wait(true);void m.openGoal(goal).finally(()=>wait(false));
    }}>重新读取工单</button>}
  </>;
}

function TaskSummary({m}: {m: MuseV9Model}) {
  const task = m.activeSheetTask!;
  const view = task.remoteId === m.view?.id ? m.view : null;
  const work = view?.projectDelivery?.work;
  const change = view?.development;
  const stages = view && view.projectDelivery?.ownerReturn?.status !== "returned" && deliveryStages(view);
  const records = task.execution?.map(line => <p key={line} className="card-desc">{line}</p>);
  return <article className="card">
    <h3 className="card-title">{task.title}</h3>
    {m.adapted.isLiveBackend && task.remoteId && !view && <PendingTask m={m} key={task.remoteId} goal={task.remoteId}/>}
    {change?.commissioned && <VersionSourceLine client={m.projectShelf} />}
    {stages && <details className="delivery-stages">
      <summary>{stages.label}　{stages.done}/{stages.steps.length} 项</summary>
      <p className="card-desc">按已办完的环节计算。每项权重相同，耗时各不相同。签收由你决定。</p>
      {change && <p className="card-desc">本单第 {change.attempt} 版。退回修改后，按新一版重新核对。</p>}
      <ol>{stages.steps.map((step, i) => <li key={step}>
        <span>{step}</span><span>{i < stages.done ? "已完成" : "待完成"}</span>
      </li>)}</ol>
    </details>}
    {change && <DevelopmentDetails change={change} scope={m.development} />}
    {change && view && m.onIntent && ["running", "paused", "awaiting_review"].includes(view.status) &&
      change.phase !== "blocked" && <button type="button" className="btn-touch btn-ghost"
        onClick={() => void m.runTaskAction(view.id, view.paused ? "resume" : "pause")}>
        {view.paused ? "继续办理" : "暂停派工"}
      </button>}
    {view && work ? <>
      {workLines(work, view.status === "awaiting_review" && !view.paused).map(line =>
        <p className="card-desc" key={line}>{line}</p>)}
      {work.responsibility && <Responsibility m={m} />}
      {records?.length ? <details className="order-records">
        <summary>查看执行记录与费用</summary>
        {records}
      </details> : null}
    </> : change ? null : records}
  </article>;
}

function Responsibility({m}: {m: MuseV9Model}) {
  const state = m.view?.projectDelivery;
  const work = state?.work;
  const roles = work?.responsibility;
  if (!state || !roles || !work) return null;
  const {review, summary, checkers, next} = roles;
  const waiting = next === "reviewInputs" || next === "reviewSummary";
  const stages = {
    check: "逐份核验原件", reviewInputs: work.summaryReady ? "独审员复核原件" : "独审员审核原件",
    summarize: summary.name + "汇总结果", reviewSummary: "独审员复算汇总结果",
    verify: "核验交付文件", accept: "由你查看并决定是否签收", done: "已签收",
  };
  const unstaffed = waiting && (state.trialNoSigner || !review.keyConfigured);
  const person = ({id,name}: {id:string; name:string}) => m.members ?
    <button type="button" className="responsible-member" onClick={() => {
      m.setSheetTarget(null);
      m.setMemberFocus(id);
      m.setMode("drawer");
    }}>{name}</button> : <span>{name}</span>;
  return <section className="order-people" aria-label="本单分工">
    <h4>本单分工</h4>
    <p>{unstaffed ? "停在独审，当前没有可签署的独审员。" :
      next === "done" ? stages.done : "下一步　" + stages[next]}</p>
    {checkers.length > 0 && <div className="order-members">{checkers.map(p =>
      <span key={p.id}>{person(p)}　已核验 {p.checked} 份</span>)}</div>}
    <div>{person(summary)}　{summary.done ? "已提交汇总" : "负责汇总，尚未提交"}</div>
    <p className="card-desc">本单已记录独审通过的原件 {review.approvedInputs}/{work.inputCount} 份
      {summary.done && (review.approvedSummary ? "，汇总已通过" : "，汇总待审核")}。</p>
    {waiting && !unstaffed && <p className="card-desc">已指定独审身份，尚未收到全部审签。无需重新派工。</p>}
  </section>;
}

function ProjectDelivery({ m }: { m: MuseV9Model }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const view = m.view;
  const state = view?.projectDelivery;
  if (!view || !state) return null;
  const waiting = view.status === "awaiting_review";
  const returned = state.ownerReturn?.status === "returned";
  const remaining = returnAvailable(view);
  const op = returned || state.releaseChanged ? null : waiting ? (state.automatic && !state.attention ? null : "advance") : view.status !== "completed" ? null : !state.verified ? "verify"
    : !state.accepted || state.pending ? "accept" : null;
  const label = waiting ? "检查独审进度" : !state.verified ? "核验交付" : state.pending ? "继续沉淀经验"
    : state.rehearsal ? "演练签收" : "签收本次交付";
  const run = async () => {
    if (busy || !op || !m.onIntent) return;
    if (op === "accept" && !state.accepted && !window.confirm(state.rehearsal
      ? "只记录本地演练签收，不代表正式验收。继续吗？" : "确认已查看并签收当前版本？获准的经验会作为候选保留。")) return;
    setBusy(true);
    setMessage("");
    try {
      const result = await m.onIntent("project." + op, view.capsuleIntegrity);
      if (result) setMessage(result.message);
    } finally { setBusy(false); }
  };
  const action = op && <button type="button" className="btn-touch btn-primary" disabled={busy}
    onClick={run}>{busy ? "正在核对…" : label}</button>;
  const artifact = view.deliverable;
  const duplicates = artifact?.duplicates;
  const inventory = artifact?.path.endsWith("/SHA256SUMS");
  return <article className="card" onDoubleClick={e => e.stopPropagation()}>
    <h3 className="card-title">{returned ? "本版文件与独审依据" : state.accepted ? "签收与经验" : waiting ? "等待独立审核" :
      view.status === "completed" ? "交付核对" : view.statusLabel}</h3>
    {view.development?.commissioned && !returned && !state.accepted && <p className="card-desc">
      {state.verified ? "交付核验通过，等待你本人签收。" : "尚未交付，暂不能下载或签收。"}
    </p>}
    {state.stopReason && <p className="card-desc" role="status">{state.stopReason}</p>}
    {state.rehearsal && <p className="card-desc">本地演练，仅在本工作区记录。</p>}
    {state.releaseChanged && <p role="alert" className="trial-note">应用文件已变化，已暂停办理和交付。请停止服务，将原包解压到空目录，再用原来的{state.rehearsal ? "演练" : "项目"}目录重启。无需重下任务。</p>}
    {state.checkFailed && <p role="alert" className="trial-note">核验未通过，暂不能交付。请核对原材料、审核记录和程序完整性，然后重新核验。</p>}
    {waiting && !state.releaseChanged && <p className="card-desc">{view.development ? "独审会核对实际写入的文件和回执。通过后会自动继续。" : pendingExplanation(view)}</p>}
    {artifact?.present && (state.verified || (!state.automatic && !view.development?.commissioned)) && (artifact.change ?
      <ChangeFiles key={view.capsuleIntegrity} view={view} onArchive={m.onIntent && view.capsuleIntegrity
        ? kind => m.onIntent!("project." + kind, view.capsuleIntegrity) : undefined} /> : <>
      {artifact.costs ? <CostReport key={view.capsuleIntegrity} data={artifact.costs} initial={m.sheetTarget?.costMonths}
        onDiscuss={m.discussions && state.verified ? async term => {
          const note = await m.discussions!.fromCosts(view.id, view.capsuleIntegrity!, term);
          m.setSpace("decisions");
          m.setSheetTarget({kind:"discussion", id:note.id});
        } : undefined} /> :
        <p className="card-desc">{duplicates ? `核对了 ${duplicates.files} 份文件，找到 ${duplicates.groups} 组内容相同的文件，共 ${duplicates.copies} 份额外副本。没有删除任何文件。`
          : (inventory ? "已生成文件校验清单，请下载核对。" : "已生成交付文件，请下载核对。")}</p>}
      {duplicates?.names?.map((names, i) =>
        <p className="card-desc" key={i} style={{ overflowWrap: "anywhere" }}>
          第 {i + 1} 组　{names.map((name, j) => <bdi key={j}>{j ? "、" : ""}{name}</bdi>)}
          {new Set(names).size < names.length && "（同名文件位于不同目录，完整位置见下载清单）"}
        </p>)}
      {artifact.handover && <div className="wish-actions">
        <a className="btn-touch btn-ghost" download="DUPLICATES.json"
          href={"data:application/octet-stream," + encodeURIComponent(artifact.handover["DUPLICATES.json"])}>下载查重报告</a>
        <a className="btn-touch btn-ghost" download="SHA256SUMS"
          href={"data:application/octet-stream," + encodeURIComponent(artifact.handover.SHA256SUMS)}>下载校验清单</a>
      </div>}
      <a className="btn-touch btn-ghost" download={artifact.costs ? "COSTS.json" : artifact.handover ? "HANDOVER.json" : duplicates ? "DUPLICATES.json" : inventory ? "SHA256SUMS" : "交付内容.txt"}
        href={"data:application/octet-stream," + encodeURIComponent(artifact.text)}>{artifact.costs ? "下载成本报告" : "下载完整交付"}</a>
    </>)}
    {m.startVersion && <section className="change-details">
      <p>要接着改这份签收版，可以另开续修工程。留在原工程开新单仍从开项原件开始。</p>
      <button type="button" className="btn-touch btn-primary" disabled={busy}
        onClick={m.startVersion}>从签收版继续修订</button>
      {m.gitVersion && m.projectShelf?.mode==="project" && m.projectShelf.version?.worktrees &&
        <ProjectWorktrees key={m.gitVersion.trial+m.gitVersion.capsuleSha256}
          source={m.gitVersion} worktrees={m.projectShelf.version.worktrees} blocked={busy} />}
    </section>}
    {state.accepted && !returned && <LearningRecord key={view.capsuleIntegrity} view={view}
      onIntent={m.adapted.isLiveBackend ? m.onIntent : undefined} />}
    {waiting && m.reviewObjective && <p className="card-desc">正在等待独审员核实本批原件和账本。若长时间没有变化，请核对审查端是否仍在运行、授权是否到期。无需重复交办。</p>}
    {remaining !== null && op === "accept" && m.onIntent && m.adapted.isLiveBackend
      ? <OwnerReturn remaining={remaining} localText={m.development?.commissioned && m.development.localText}
          note={m.org.saved?.goal === view.id && !m.org.pin
            ? m.org.turns.slice().reverse().find(t => t.mode === "note")?.text : undefined}
          busy={busy} onIntent={m.onIntent}>{action}</OwnerReturn>
      : action}
    {(!state.work?.responsibility || !m.activeSheetTask) && state.participants && state.participants.length > 0 && m.members && <>
      <p className="card-desc">已提交回执的成员共 {state.participants.length} 人，点名字查看分工。</p>
      <div className="member-actions">{state.participants.map(p =>
        <button type="button" key={p.id} onClick={() => {
          m.setSheetTarget(null);
          m.setMemberFocus(p.id);
          m.setMode("drawer");
        }}>{p.name} · {p.receipts} 份</button>)}</div>
    </>}
    {message && !returned && <p role="status" className="card-desc">{message}</p>}
  </article>;
}
