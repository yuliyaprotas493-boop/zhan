import { useState } from "react";
import type { WorkbenchView } from "../workbenchFacts";
import type { MuseV9ShellProps } from "./shellProps";
import { describeMethod, reuseChoice, reuseLabels } from "./learning";

type Props = { view: WorkbenchView; onIntent?: MuseV9ShellProps["onIntent"] };
type Choice = NonNullable<ReturnType<typeof reuseChoice>>;

function ReuseControl({ choice, onIntent, local }: { choice: Choice; onIntent: Props["onIntent"]; local?:boolean }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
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
    <p role="status"><strong>下次能否参考？</strong>　{reuseLabels[choice.status]}</p>
    {choice.action && <>
      <p className="card-desc">{choice.files && local
        ? "另行允许后，复核程序会核验本次共同改动。下次在这个项目修订同一批原件时，施工程序可核对关联文件有没有漏改。不会带入旧原话或扩大改动范围。"
        : choice.files
        ? "你允许并通过独审后，工程作者领取同一项目、同一份原件的新任务时，能看到本次一起改过的文件名。提醒中不含原话或代码，不会自动改文件或扩大权限。"
        : "你允许并通过独立审查后，只有本项目再对同一对象做相同操作时，才可参考这次核准的入口位置。建议里不带原话或代码。新任务仍需授权，不会自动启动。"}</p>
      {choice.status === "disabled" && <p className="card-desc">如果之前已经通过独立审查，再次允许可立即生效。</p>}
      {choice.action === "stop" && <p className="card-desc">停止后，后续派工不再参考这次记录。</p>}
      {onIntent && <div className="wish-actions">
        <button type="button" className="btn-ghost" disabled={busy}
          onClick={event => { if (event.detail <= 1) void change(); }}>
          {busy ? "正在提交…" : choice.action === "allow" ? "允许复用并送独审" : "停止复用"}
        </button>
      </div>}
    </>}
    {message && <p role="status" className="card-desc">{message}</p>}
  </div>;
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
    {choice && <ReuseControl key={choice.revision} choice={choice} onIntent={onIntent}
      local={view.development?.engineerId==="local-text-editor" && view.development.reviewerId==="local-text-auditor"} />}
  </section>;
}
