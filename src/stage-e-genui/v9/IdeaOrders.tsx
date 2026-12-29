import { useLayoutEffect, useMemo, useState } from "react";
import { interruptedReview } from "../development";
import type { PendingStep, ProjectFollowUp, ProjectShelf } from "../projectShelf";
import type { Topic } from "./discussions";

type Reader = Extract<ProjectShelf, {mode:"personal"}>["followUps"];
type Snapshot = {
  reader: Reader;
  topics: Topic[];
  byTopic: Map<string, ProjectFollowUp[]>;
  incomplete: boolean;
  retry?: () => void;
};

const retryDelays = [2000, 5000, 12000];
const labels = {
  recorded:"已交办", queued:"待处理", working:"办理中", attention:"需进工程查看",
  returned:"有回件，请打开原单核对", stopped:"已停止续办", sentBack:"原单已退回", accepted:"已签收",
};
export const incompleteOrders = "有些工程暂时无法核对，请勿重复交办。";

type Step = {line:string} & ({action:"wait"; stopped:string} | {action:"hold"} | {action:"open"; relay:string});
const steps: Record<PendingStep["step"], Step> = {
  author:        { line:"等待工程作者交回，你暂时无需操作。", action:"wait", stopped:"等待工程作者交回。" },
  candidate:     { line:"工程作者已交回，请打开原单继续核对。", action:"open",
    relay:"工程作者已交回，本机将按原单核对并生成试件。你暂时无需操作。" },
  review:        { line:"修改已送审，等待独审员审查。你暂时无需操作。", action:"wait", stopped:"修改已送审，等待独审员审查。" },
  reviewReceived:{ line:"独审方已接件，等待实测。尚无审查结论，你暂时无需操作。", action:"wait", stopped:"独审方已接件，等待实测。尚无审查结论。" },
  reviewClaimed: { line:"独审方已接件，尚无结论。你暂时无需操作。", action:"wait", stopped:"独审方已接件，等待回执。" },
  reviewHeld:    { line:"尚无独审结论，需独审方复核。你无需操作，请勿重复交办。", action:"hold" },
  reviewUnresolved: { line:interruptedReview, action:"hold" },
  reviewIssue:   { line:"独审交回的材料不齐，需独审方补充复核。请勿重复提交。", action:"hold" },
  receipt:       { line:"试件已核对，请打开原单，让独审方继续核对实际写入的回执。", action:"open",
    relay:"等待独审方核对实际写入的回执。你暂时无需操作。" },
  reviewReply:   { line:"独审材料已到，请打开原单核对。", action:"open",
    relay:"独审材料已到，本机将按原单核对。你暂时无需操作。" },
  processing:    { line:"工程还需继续处理，请打开原单查看下一步。", action:"open",
    relay:"本机将按原单继续处理。你暂时无需操作。" },
};

function continuing(item: ProjectFollowUp) {
  return item.phase === "queued" || item.phase === "working";
}

function progress(item: ProjectFollowUp) {
  return item.phase === "recorded" || item.phase === "stopped" || continuing(item) ? item.progress : undefined;
}

function status(item: ProjectFollowUp) {
  const stage = progress(item);
  if (!stage) return labels[item.phase];
  const step = steps[stage.step];
  if (item.phase === "stopped") return `已停止续办 · 第 ${stage.round} 轮 · ${step.action === "wait" ? step.stopped : step.line}`;
  const line = !continuing(item) ? step.line : step.action === "open" ? step.relay
    : step.action === "wait" ? "已允许接收回件。" + step.line : step.line;
  return `第 ${stage.round} 轮 · ${line}`;
}

// Do not announce an unchanged refresh, but always replace a changed handoff link.
function unchanged(previous: Snapshot | undefined, next: Snapshot) {
  if (!previous || previous.reader !== next.reader || previous.topics !== next.topics ||
      previous.incomplete !== next.incomplete || previous.retry !== next.retry || previous.byTopic.size !== next.byTopic.size) return false;
  for (const [id, rows] of next.byTopic) {
    const old = previous.byTopic.get(id);
    if (old?.length !== rows.length || rows.some((row, i) => {
      const before = old[i];
      return row.revision !== before.revision || row.id !== before.id || row.title !== before.title || row.link !== before.link ||
        row.changed !== before.changed || row.phase !== before.phase ||
        row.progress?.round !== before.progress?.round || row.progress?.step !== before.progress?.step;
    })) return false;
  }
  return true;
}

// One read for the visible list or the current discussion, never one per card.
// The response may also cover other ideas. Keep only exact visible revisions.
function useOrders(reader: Reader, topics: Topic[], mode: "list" | "search" | "detail") {
  const [result, setResult] = useState<Snapshot>();
  useLayoutEffect(() => {
    setResult(undefined);
    if (!reader || !topics.length) return;
    const revisions = new Map(topics.map(t => [t.id, t.revision]));
    let seq = 0, retries = 0;
    let closed = false, reading = false;
    let timer: number | undefined;
    const retry = () => {
      if (closed || reading || document.hidden) return;
      window.clearTimeout(timer);
      setResult(previous => previous && {...previous, retry:undefined});
      void read();
    };
    const read = async () => {
      if (closed || reading || document.hidden) return;
      reading = true;
      const request = ++seq;
      const byTopic = new Map<string, ProjectFollowUp[]>();
      let incomplete = false;
      let active = false;
      let waiting = false;
      try {
        const {items, blocked} = await reader.read("progress");
        if (seq !== request) return;
        incomplete = blocked > 0;
        for (const item of items) {
          if (!revisions.has(item.topicId)) continue;
          if (revisions.get(item.topicId) !== item.revision) {
            incomplete = true;
            continue;
          }
          const rows = byTopic.get(item.topicId) ?? [];
          rows.push(item);
          byTopic.set(item.topicId, rows);
          const stage = progress(item);
          if (continuing(item)) {
            if (stage && (stage.step === "receipt" || steps[stage.step].action !== "open")) waiting = true;
            else active = true;
          } else if (mode === "detail" && item.phase !== "stopped" && stage && steps[stage.step].action === "wait") waiting = true;
        }
      } catch {
        if (seq !== request) return;
        byTopic.clear();
        active = waiting = false;
        incomplete = true;
      }
      reading = false;
      // A handoff may briefly lock one project. Only a complete read renews the retry budget.
      if (!incomplete) retries = 0;
      const recheck = incomplete && retries < retryDelays.length ? retryDelays[retries++] : 0;
      const next = {reader, topics, byTopic, incomplete,
        retry: mode === "detail" && incomplete && !recheck ? retry : undefined};
      setResult(previous => unchanged(previous, next) ? previous : next);
      const normal = active ? 6000 : waiting ? 30000 : 0;
      const delay = normal && recheck ? Math.min(normal, recheck) : normal || recheck;
      if (delay) timer = window.setTimeout(read, delay);
    };
    const visibility = () => {
      ++seq;
      reading = false;
      window.clearTimeout(timer);
      setResult(undefined);
      // On focus the discussion itself also refreshes. Let it invalidate this view first.
      if (!document.hidden) timer = window.setTimeout(read, 120);
    };
    document.addEventListener("visibilitychange", visibility);
    if (mode === "search") timer = window.setTimeout(read, 120);
    else queueMicrotask(() => { if (!seq) void read(); });
    return () => {
      closed = true;
      ++seq;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [reader, topics, mode]);
  return result?.reader === reader && result?.topics === topics ? result : undefined;
}

export function useIdeaOrders(reader: Reader, topics: Topic[], searching = false) {
  return useOrders(reader, topics, searching ? "search" : "list");
}

export function OrderSummary({item}: {item: ProjectFollowUp}) {
  return <span className="card-compact-row">
    <span className="card-desc"><bdi>{item.title}</bdi>　{item.changed && "旧单 · "}{status(item)}</span>
  </span>;
}

export function useDiscussionOrders(reader: Reader, topic?: Topic) {
  const topics = useMemo(() => topic ? [topic] : [], [topic]);
  return useOrders(reader, topics, "detail");
}

export function IdeaOrders({result, topic, inspect}: {
  result?: Snapshot; topic: Topic; inspect: (item: ProjectFollowUp) => void;
}) {
  if (!result) return <p role="status" className="card-desc">正在核对交办记录…</p>;
  const rows = result.byTopic.get(topic.id) ?? [];
  return <>
    {result.incomplete && <p role="alert" className="wish-caution">{incompleteOrders}</p>}
    {result.retry && <button type="button" className="btn-ghost"
      onClick={event => { if (event.detail <= 1) result.retry?.(); }}>重新核对交办记录</button>}
    {rows.map(row => <section key={row.id} className="wish-event" aria-label={row.title}>
      <h4 className="card-title">已交办　<bdi>{row.title}</bdi></h4>
      {row.changed && <p className="wish-caution">这是旧单。想法已改写，原单保留交办时的文字。</p>}
      {(row.phase !== "recorded" || row.progress) && <p role="status">{status(row)}</p>}
      {row.phase === "recorded" && row.progress && steps[row.progress.step].action === "open" &&
        <p className="card-desc">点「核对原工程」，确认授权范围后点「打开原单」。</p>}
      {row.phase === "stopped" && row.progress && steps[row.progress.step].action !== "hold" &&
        <p className="card-desc">如需继续接收回件，请打开原单，离开工程时选「返回并接收回件」。</p>}
      <button type="button" className={row.changed ? "btn-ghost" : "btn-primary"} onClick={() => inspect(row)}>核对原工程</button>
    </section>)}
  </>;
}
