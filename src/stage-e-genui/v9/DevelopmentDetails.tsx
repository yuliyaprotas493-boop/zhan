import { useState } from "react";
import { commissionedCost, commissionedRecords, textCost, type DevelopmentScope } from "../development";
import type { WorkbenchView } from "../workbenchFacts";
import type { V9IntentResult } from "./types";
import "./styles/development.css";

type Change = NonNullable<WorkbenchView["development"]>;

// Presentation only. Keep the original strings, including every technical check.
function isTechnical(text: string) {
  return /源码|源代码|源文件|变量|函数|行号|文件号|\d+\s*号文件|(?:文件|参考页|代码行)\s*(?:编号)?\s*#?\d/.test(text)
    || /\.(?:[cm]?[jt]sx?|css|scss|html?|json|vue|svelte|py|go|rs|java|cpp|sql|yaml|yml|sh)\b/i.test(text)
    || /[\w.-]+[/\\][A-Za-z_]|\w+\(\)|=>|===|`[A-Za-z_]\w*`/.test(text)
    || /[a-z]{2,}[A-Z][a-z]|[A-Za-z]\w*_[A-Za-z]|\b[A-Za-z_]\w*\.[a-z_]\w*\b/.test(text);
}

function ChangeBrief({ change, delivered = false }: { change: Change; delivered?: boolean }) {
  const program=change.engineerId==="local-text-editor" && change.reviewerId==="local-text-auditor";
  const original = change.original.trim();
  const goal = change.understanding?.trim();
  const firstReturn = change.attempt > 1 && change.roundReviews?.length === 1 &&
    change.roundReviews[0].attempt === 1 && change.roundReviews[0].decision === "revise";
  const checks: string[] = [], technical: string[] = [];
  for (const item of change.acceptance ?? []) {
    if (isTechnical(item)) technical.push(item);
    else if (![original, goal].includes(item.trim())) checks.push(item);
  }
  return <div className="change-details change-brief">
    {([...change.original].length > 80 || original.includes("\n")) && <details>
      <summary>查看完整原话</summary>
      <p>{change.original}</p>
    </details>}
    {goal && goal !== original && <p><strong>{delivered ? "本版目标" : change.commissioned ? "工程作者的理解" : "绽的理解"}</strong>　{goal}</p>}
    {change.recalled === true && <p>这次参考了本项目以前获准复用的入口位置。</p>}
    {change.review && <p><strong>第 {change.attempt} 版{program ? "逐字复核结论" : "功能独审结论"}</strong>　{change.review}</p>}
    {change.roundReviews?.length === 2 && !change.review ?
      <section aria-label="两次退回意见">
        {change.roundReviews.map(item => <p key={item.attempt}>
          <strong>第 {item.attempt} 版退回</strong>　{item.reason}
        </p>)}
      </section> : change.feedback && (change.review
      ? <details><summary>上一版为什么退回</summary><p>{change.feedback}</p></details>
      : <p><strong>{firstReturn ? "第 1 版退回意见" : "独审退回意见"}</strong>　{change.feedback}</p>)}
    {!!checks.length && <>
      <strong>{program ? "本机文字修订的核对项" : change.commissioned ? "工程作者提交的核对项" : "绽建议的核对项"}</strong>
      <p className="card-desc">{program ? "独立程序核对每个字节。文字的含义、版式和实际使用效果仍需你判断。" : "这些是根据原话拟的建议。实际验证了什么，请看独审结论。"}</p>
      <ol>{checks.map((text, i) => <li key={i}>{text}</li>)}</ol>
    </>}
    {!!technical.length && <details className="technical-checks">
      <summary>技术核对条目</summary>
      <ol>{technical.map((text, i) => <li key={i}>{text}</li>)}</ol>
    </details>}
  </div>;
}

function LocalCalls({ change }: { change: Change }) {
  const returned = change.calls.filter(c => c.settled);
  const tokens = returned.every(c => c.tokens != null)
    ? returned.reduce((total, c) => total + c.tokens!, 0) : undefined;
  return <>
    <p>第 {change.attempt} 版 · 本机 {change.model}</p>
    {returned.length > 0 && <p>累计已核账 {returned.length} 次{tokens != null && `，共 ${tokens} token`}</p>}
    {(change.attempt === 2 && change.calls.every(c => c.attempt === 1 || c.attempt === 2)
      ? [1, 2] : [0]).map(attempt => {
      const calls = change.calls.filter(c => !attempt || c.attempt === attempt);
      const settled = calls.filter(c => c.settled);
      return calls.length ? <div key={attempt}>
        {!!attempt && <p><strong>第 {attempt} 版</strong>　已核账 {settled.length} 次
          {!!settled.length && settled.every(c => c.tokens != null) &&
            `，共 ${settled.reduce((sum, c) => sum + c.tokens!, 0)} token`}</p>}
        {calls.map((c, i) => <p key={i}>{c.name} · 第 {i + 1} 次调用　{c.settled ?
          <>{c.status === "succeeded" ? "已返回" : "未成功"}{c.tokens != null && ` · ${c.tokens} token`}
            {c.durationMs != null && ` · ${(c.durationMs / 1000).toFixed(1)} 秒`}</> :
          c.status === "absent" ? "未派发" : "等待核账"}</p>)}
      </div> : null;
    })}
  </>;
}

export function DevelopmentDetails({ change, scope }: { change: Change; scope?: DevelopmentScope }) {
  const local=scope?.commissioned && scope.localText;
  // The task and the result share ChangeFiles once the delivery is verified.
  const delivered = change.phase === "delivery";
  return <>
    <p className="card-desc" role="status">{change.summary}</p>
    {change.commissioned && <div className="change-details">
      <p><strong>本单第 {change.attempt} 版</strong>　{local ? "本机文字修订，只改副本，不判断语义或程序行为。" : "受托工程作者负责修改，独审员另行核验。"}{change.paths?.length
        ? `本版回件涉及 ${change.paths.length} 份文件。` : null}</p>
      {scope?.commissioned && <p>本项目授权上限为 {scope.orders} 张工单。共有 {scope.sources} 份{local ? "文件" : "源码"}，每版最多改 {scope.files} 份副本。</p>}
      <p>{local ? textCost : commissionedCost}</p>
    </div>}
    {!delivered && <ChangeBrief change={change} />}
    <details className="order-records change-details">
      <summary>分工与施工记录</summary>
      {change.commissioned ? commissionedRecords(change).map(line => <p key={line}>{line}</p>)
        : <LocalCalls change={change} />}
      {change.rationale && <p><strong>设计说明</strong>　{change.rationale}</p>}
      {change.preflight === "clean" && <p>已预检支持的源码语法和声明，功能仍以独审实测为准。</p>}
      {change.preflight === "unavailable" && <p>本机没有完成语法预检，交付前仍需要独审实测。</p>}
      {!delivered && change.paths?.map(path => <p key={path}><bdi>{path}</bdi></p>)}
      {change.commissioned && <p>接单时的常设职责如下。具体参与情况以回执为准。</p>}
      <details open={change.commissioned}>
        <summary>常设职责</summary>
        {change.roles.map(role => <p key={role.role}><strong>{role.role}</strong>
          {role.name && role.name !== role.role && ` · ${role.name}`}　{role.duty}</p>)}
      </details>
    </details>
  </>;
}

function save(name: string, data: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([data], {type: "application/octet-stream"}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

type ChangeDownload = import("../changeDownload").ChangeDownload;

export function ChangeFiles({ view, onArchive }: { view: WorkbenchView; onArchive?: (kind: ChangeDownload) => void | Promise<V9IntentResult> }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const bundle = view.deliverable?.change;
  const state = view.projectDelivery;
  if (!bundle || !view.deliverable?.present || !state?.verified || state.checkFailed ||
    state.releaseChanged || view.status !== "completed") return null;
  const download = async (kind: ChangeDownload = "archive") => {
    if (!onArchive || busy) return;
    setBusy(true);
    setMessage("");
    try {
      const result = await onArchive(kind);
      setMessage(result && result.message || "无法确认下载结果，请查看浏览器的下载记录。");
    } catch {
      setMessage("无法下载文件，请检查连接和授权后重试。");
    } finally { setBusy(false); }
  };
  const returned = state.ownerReturn?.status === "returned";
  const label = "zhan-" + bundle.trial.slice(0, 12);
  const change = view.development;
  const files = change?.paths;
  const total = change?.commissioned && change.trialSourceCount;
  const local=change?.engineerId==="local-text-editor" && change.reviewerId==="local-text-auditor";
  return <section className="change-details change-delivery">
    <p><strong>{files?.length ? `副本中修改了 ${files.length} 份文件` : "修改已在副本中核验"}</strong>。
      {returned ? "下载仅供回看，不会改动原项目。" : "下载不会改动原项目，也不会替你签收。"}</p>
    {onArchive && <>
      {!!total && <p>{local ? "完整试用副本" : "试用源码"}包含本次交办的全部 {total} 份文件，已放入核验过的修改。请解压到新目录，{local ? "核对内容、语义和版式。" : "按项目原有方式试用。"}</p>}
      <div className="wish-actions">
        {!!total && <button type="button" className="btn-primary is-blue" disabled={busy}
          onClick={event => { if (event.detail <= 1) void download("trial-copy"); }}>
          {local ? "下载完整试用副本" : "下载试用源码"}
        </button>}
        <button type="button" className={total ? "btn-ghost" : "btn-primary is-blue"} disabled={busy}
          onClick={event => { if (event.detail <= 1) void download(); }}>
          {busy ? "正在准备 ZIP…" : "下载修改前后文件"}
        </button>
      </div>
      {change?.commissioned && <details>
        <summary>查看独审依据</summary>
        <p>核对包包含你的原话、{local ? "文件改动" : "源码改动"}、独审日志与签名回执，可能含有私密内容。请留在本机保管。</p>
        <button type="button" className="btn-ghost" disabled={busy}
          onClick={event => { if (event.detail <= 1) void download("proof"); }}>下载独审核对包</button>
      </details>}
      {message && <p role="status" className="card-desc">{message}</p>}
    </>}
    {change && <ChangeBrief change={change} delivered />}
    {onArchive && <>
      <p>修改前后文件包只含改过的文件和《如何试用.txt》，不含完整应用。</p>
      {!returned && !total && <p><strong>试用</strong>　先复制一份本次提交的原项目。解压后，把“修改后”里的文件按原目录覆盖到副本中。</p>}
    </>}
    {!state.accepted && !returned && <p className="change-try">在副本里把你原来想做的事试一遍，看看结果是否符合预期，再决定是否签收。</p>}
    {onArchive && <p><strong>撤回</strong>　用“修改前”里的文件按原目录覆盖回去。若副本又改过，请先备份并核对差异。</p>}
    <details>
      <summary>对照原文看修改</summary>
      {files?.map(path => <p key={path}><bdi>{path}</bdi></p>)}
      <p className="card-desc">每段修改中，行首的减号表示删去，加号表示新增。其余原文用来定位。</p>
      <pre tabIndex={0} aria-label="修改前后逐行对照">{bundle.forward}</pre>
    </details>
    <details>
      <summary>{returned ? "下载本版 Git 补丁" : "使用 Git 补丁"}</summary>
      {!returned && <p>请保存两个补丁。在原项目副本的根目录应用修改补丁，撤销时在同一副本应用回退补丁。若副本又改过，请先备份并核对差异。</p>}
      <div className="wish-actions">
        <button type="button" className="btn-ghost" onClick={() => save(label + ".patch", bundle.forward)}>下载修改补丁</button>
        <button type="button" className="btn-ghost" onClick={() => save(label + "-undo.patch", bundle.reverse)}>下载回退补丁</button>
      </div>
    </details>
  </section>;
}
