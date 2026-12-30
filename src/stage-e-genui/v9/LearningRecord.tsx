import { useState } from "react";
import type { WorkbenchView } from "../workbenchFacts";
import type { MuseV9ShellProps } from "./shellProps";
import { canCompare, describeMethod, followupRequest, reuseChoice, reuseEvidence, reuseSummary } from "./learning";

type Props = { view: WorkbenchView; onIntent?: MuseV9ShellProps["onIntent"] };
type Choice = NonNullable<ReturnType<typeof reuseChoice>>;

const stamp = (ms: number) => new Date(ms).toLocaleString("zh-CN", {hour12:false});

function ReviewDetails({ view, choice }: Props & { choice: Choice }) {
  const e = reuseEvidence(view);
  return <details>
    <summary>查看复用独审依据</summary>
    {!e ? <p>{choice.status==="blocked" ? "独立复核记录核对不足，无法确认撤回详情。本次签收仍有效。" :
      "暂时无法核对这份记录的独审明细。签收只确认本次交付。"}</p> : <>
      <p><strong>核对范围</strong>　{choice.files
        ? `只核对本项目这次签收时共同改动的 ${e.files} 份文件，不能据此认定文件彼此依赖。`
        : "只核对本项目这版原件上的入口选择。对象或操作变了，就要重新判断。"}</p>
      <p>{choice.files ? "交接记录由" : "入口判断由"}<bdi>{e.custodian}</bdi>{choice.files ? "保管" : "负责"}，
        <bdi>{e.reviewer}</bdi>负责独审，任期自 {stamp(e.termStartMs)} 起。
        {e.signer === "text" ? "指定签署方为本机文字复核程序。" : "指定签署方为项目绑定的独审方。"}</p>
      <p><strong>核对结果</strong>　{e.verdict === "retracted" && e.confirmedMs && e.retractedMs
        ? `原确认已验签，于 ${stamp(e.confirmedMs)} 入账。成员账本另有独立复核记录，这条经验于 ${stamp(e.retractedMs)} 正式撤回。`
        : e.verdict === "confirmed" && e.confirmedMs
        ? `已验签，原始回执和独审任命均已核对。成员经验于 ${stamp(e.confirmedMs)} 确认入账，独审任务已结束。`
        : e.verdict === "rejected" ? "已核对独审方的拒绝签名。本次签收仍有效。"
        : e.verdict === "waiting" ? "已允许送审，等待独审方签署。"
        : e.verdict === "unasked" ? "签收只确认本次交付。尚未单独允许复用或送审。"
        : "未能核实完整的独审记录，不能据此复用。"}</p>
      <p><strong>本次派工</strong>　{choice.files
        ? e.priorGroups ? `接单时列入了 ${e.priorGroups} 组历史联改记录供核对，无法证明施工者实际看过提示。`
          : "接单时没有列入历史联改记录。"
        : view.development?.recalled === true ? "已核对本次沿用历史入口选择的回执。" : "未核实本次沿用了历史入口选择。"}</p>
      {choice.status === "blocked" ? <p>本次签收和原独审记录保留。后续派工不能再借用这条经验，原确认也不能用来恢复它。</p> :
        <p>{choice.status === "disabled" && "本项目已停止借用。"}停止复用只影响后续派工，保留签收和既有独审记录，不会正式撤回成员经验。新任务仍需另行授权。</p>}
      <p className="card-desc">校验值前 12 位　原始回执 {e.receiptTag} · 候选经验 {e.candidateTag}
        {e.requestTag && " · 复用申请 " + e.requestTag} · 签署公钥指纹 {e.keyTag}
        {e.retractionTag && " · 撤回记录 " + e.retractionTag}</p>
    </>}
  </details>;
}

function ReuseControl({ view, choice, onIntent }: Props & {choice: Choice}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const local = view.development?.engineerId==="local-text-editor" && view.development.reviewerId==="local-text-auditor";
  const change = async () => {
    if (!choice.action || !onIntent || busy) return;
    setBusy(true);
    setMessage("");
    try {
      const result = await onIntent("project.learning." + choice.action, choice.revision);
      setMessage(result ? result.message : "请重新查看复用设置。");
    } catch {
      setMessage("未能确认设置，请重新查看任务。");
    } finally { setBusy(false); }
  };
  return <div className="order-records">
    <p role="status"><strong>下次能否参考？</strong>　{reuseSummary(view)}</p>
    <ReviewDetails view={view} choice={choice} />
    {choice.action && <>
      <p className="card-desc">
        {choice.status === "available" && "需要你另行允许，再由独审方核验。"}
        {choice.status === "waiting" && "通过独审后才能复用。"}
        {choice.status === "disabled"
        ? "再次允许后，系统会核对原独审记录。仍有效即可恢复复用，无需重签。"
        : choice.files && local
        ? "本项目下次修订同一批原件时，施工程序可核对关联文件有没有漏改。不会带入旧原话或扩大改动范围。"
        : choice.files
        ? "工程作者领取同一项目、同一份原件的新任务时，能看到本次一起改过的文件名。提醒中不含原话或代码，不会自动改文件或扩大权限。"
        : "本项目再次对同一对象做相同操作时，可参考这次核准的入口位置。建议里不带原话或代码。新任务仍需授权，不会自动启动。"}</p>
      {choice.action === "stop" && <p className="card-desc">停止后，后续派工不再参考这次记录。</p>}
      {onIntent && <div className="wish-actions">
        <button type="button" className="btn-ghost" disabled={busy}
          onClick={event => { if (event.detail <= 1) void change(); }}>
          {busy ? "正在提交…" : choice.action === "stop" ? "停止复用"
            : choice.status === "disabled" ? "再次允许复用" : "允许复用并送独审"}
        </button>
      </div>}
    </>}
    {message && <p role="status" className="card-desc">{message}</p>}
  </div>;
}

function Comparison({view,onIntent,future=false}:Props & {future?:boolean}) {
  const [busy,setBusy]=useState(false);
  const [message,tell]=useState("");
  async function compare() {
    if (!onIntent || busy) return;
    setBusy(true);
    tell("");
    try {
      const result=await onIntent(future?"project.learning-followup":"project.learning-check",
        future ? followupRequest(view)?.revision : view.capsuleIntegrity);
      tell(result && result.message || "未能完成核对。");
    } catch {
      tell("核对中断，请稍后重试。");
    } finally {setBusy(false)}
  }
  return <details>
    <summary>{future?"后续工单还会一起改这些文件吗？":"这次改动和以往有多少重合？"}</summary>
    {future ? <p>按派工顺序，取锁定这版记录且已签收的最近五单。只统计文件重合，不能凭此判断是否受益。停用后再允许会重新计数。</p> :
      <p>逐份核对本次签收的文件，再对照派工时允许参考、目前仍获准的联改记录。重合只能说明改过相同的文件，无法证明施工者用了提示或提高了效率。</p>}
    <button type="button" className="btn-touch btn-ghost" disabled={busy} onClick={()=>void compare()}>
      {busy?"正在核对原件和签收版…":future?"复核后续工单":"与历史联改记录核对"}
    </button>
    {message && <p role="status">{message}</p>}
  </details>;
}

export function LearningRecord({ view, onIntent }: Props) {
  const state = view.projectDelivery;
  if (!state?.accepted) return null;
  const choice = reuseChoice(view);
  const methods = [...new Set(state.methods ?? [])];
  return <section className="change-details" aria-label="签收后的经验">
    <p>{state.rehearsal ? "演练已签收" : "已签收"}
      {state.learned != null && `，保留了 ${state.learned} 条经验记录`}。
      {state.authorLearned != null && `其中 ${state.authorLearned} 条来自本次修改方案的制定过程。`}
      {!!state.handoffLearned && `其中 ${state.handoffLearned} 条来自工程交接和独审记录，由首席工程师与知识总管保管。`}
      {state.pending && "还有记录尚未保存。"}
      {!choice && "未经确认不会自动复用。"}</p>
    {methods.length > 0 && <>
      <strong>留下的做法</strong>{state.learned != null && state.learned > methods.length && "（相同做法只列一次）"}
      <ol>{methods.map(method => <li key={method}>{describeMethod(method, state.work)}</li>)}</ol>
    </>}
    {onIntent && canCompare(view) && <Comparison key={view.capsuleIntegrity+":"+(choice?.revision??"")} view={view} onIntent={onIntent}/>}
    {onIntent && followupRequest(view) && <Comparison future key={"after-"+choice?.revision} view={view} onIntent={onIntent}/>}
    {choice && <ReuseControl key={(choice.status==="blocked"?"closed-":"")+choice.revision} view={view} choice={choice} onIntent={onIntent}/>}
  </section>;
}
