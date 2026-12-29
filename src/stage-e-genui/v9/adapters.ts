import type { WorkbenchFacts, WorkbenchView } from "../workbenchFacts";
import { readCost, readStructuredViews, readVerdictLabel } from "../structuredRead.ts";
import { plainLine } from "./plainText.ts";
import { progressLine, summaryName, workLines } from "./orderProgress.ts";
import type { V9ChatThread, V9Decision, V9Deliverable, V9Task } from "./types";

export interface V9WorkspaceData {
  decisions: V9Decision[];
  tasks: V9Task[];
  deliverables: V9Deliverable[];
  isLiveBackend: boolean;
}

export function defaultChatThreads(): V9ChatThread[] {
  return [{ id: "th-main", title: "Muse", updatedAt: Date.now(), messages: [] }];
}

function rec(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

function text(v: unknown): string {
  return typeof v === "string" ? v : "";
}

function phaseLines(view: WorkbenchView): string[] {
  const phase = rec(view.phaseCheckpoint);
  const nodes = rec(phase?.nodes);
  if (!nodes) return [];
  const order = Array.isArray(phase?.nodeOrder) ? phase.nodeOrder.map(String) : Object.keys(nodes);
  const lines: string[] = [];
  for (const id of order) {
    const node = rec(nodes[id]);
    if (!node) continue;
    const status = text(node.recordStatus);
    const label =
      status === "recorded" ? "已记录" : status === "active" ? "进行中" : status === "reopened" ? "重新打开" : status === "declared" ? "已列出" : status;
    const name = plainLine(text(node.title) || text(node.name) || id);
    if (name) lines.push(label ? `${name} · ${label}` : name);
  }
  return lines;
}

function stepLines(view: WorkbenchView): string[] {
  const views = readStructuredViews(view);
  const table = views.items.find((item) => item.type === "Table");
  if (table && table.type === "Table") {
    return table.rows
      .map((row) => {
        const purpose = plainLine(text(row.purpose));
        const state = plainLine(text(row.stateLabel));
        if (!purpose) return "";
        return state ? `${purpose} · ${state}` : purpose;
      })
      .filter(Boolean);
  }
  const units = Array.isArray(view.kernel?.units) ? view.kernel.units : [];
  return units
    .map((unit) => {
      const row = rec(unit);
      if (!row) return "";
      const purpose = plainLine(text(row.purpose));
      const state = plainLine(text(row.stateLabel));
      if (!purpose) return "";
      return state ? `${purpose} · ${state}` : purpose;
    })
    .filter(Boolean);
}

function executionLines(view: WorkbenchView): string[] {
  // Commissioned changes share the detailed work order, including its external cost boundary.
  if (view.development?.commissioned) return [];
  const facts = rec(view.executionFacts);
  if (!facts) return [];
  const lines: string[] = [];
  const add = (label: string, value: unknown) => {
    const line = plainLine(text(value));
    if (line) lines.push(label + "　" + line);
  };
  const state = view.projectDelivery;
  const checking = state && !state.verified && view.status === "completed";
  add("状态", checking ? (state.checkFailed || state.releaseChanged ? "交付核验未通过" : "交付待核验") : view.statusLabel);
  if (view.development) {
    add("办理情况", view.development.summary);
    if (view.development.calls.some(c => c.status === "succeeded" && c.settled)) add("首个动作", "本机分析项目材料");
  } else if (view.projectDelivery && text(facts.owner).startsWith("mem_local_inventory_")) {
    add("负责人", "文件核验组");
    add("首个动作", "计算文件校验值");
  } else {
    add("负责人", facts.owner);
    add("首个动作", facts.firstAction);
  }
  add(state ? "执行费用" : "费用", view.costLabel);
  const pending = view.status === "awaiting_review" && state?.work && !state.work.unsettled ? null : facts.pending;
  const counts = [["回执", facts.receiptCount], ["交接", facts.handoffs], ["待处理", pending]] as const;
  for (const [label, count] of counts) {
    if (typeof count === "number" && Number.isSafeInteger(count) && count >= 0) lines.push(label + "　" + count);
  }
  add("审查", facts.review);
  add("验收", facts.acceptance);
  return lines;
}

function resultSections(view: WorkbenchView): { title: string; lines: string[] }[] {
  if (view.development?.commissioned) return [];
  const sections: { title: string; lines: string[] }[] = [];
  const verdict = plainLine(readVerdictLabel(view) || view.statusLabel || "");
  if (verdict) sections.push({ title: "结论", lines: [verdict] });
  const execution = executionLines(view);
  if (view.projectDelivery?.work) execution.unshift(...workLines(view.projectDelivery.work, false));
  if (execution.length) sections.push({ title: "执行情况", lines: execution });
  const done = view.kernel?.doneCount;
  const total = view.kernel?.unitCount;
  if (typeof done === "number" && typeof total === "number") {
    sections.push({ title: "进度", lines: [`已完成 ${done}/${total} 步`] });
  }
  const cost = readCost(view);
  if (cost.basis) sections.push({ title: "费用", lines: [plainLine(cost.label + (cost.amount ? " · " + cost.amount : ""))] });
  const steps = stepLines(view);
  if (steps.length) sections.push({ title: "步骤", lines: view.projectDelivery
    ? steps.map((line, i) => line.replace("项目材料处理 hash", "核验第 " + (i + 1) + " 份文件")
      .replace("项目材料处理 index", "生成" + summaryName(view.projectDelivery?.work)))
    : steps });
  const phases = phaseLines(view);
  if (phases.length) sections.push({ title: "阶段", lines: phases });
  return sections;
}

function focusSummary(view: WorkbenchView): string {
  const verdict = plainLine(readVerdictLabel(view) || "");
  const acceptance = plainLine(text(rec(view.executionFacts)?.acceptance));
  if (acceptance) return acceptance;
  if (view.task_passed === false) return "任务未通过";
  if (view.task_passed === true) return "任务已通过";
  if (view.status === "completed" || (view.statusLabel || "").includes("完成")) return "已完成";
  if (verdict) return verdict.length > 12 ? verdict.slice(0, 12) : verdict;
  return "";
}

export function adaptFactsToV9(
  facts: WorkbenchFacts | null | undefined,
  view: WorkbenchView | null | undefined,
  commissioned = view?.development?.commissioned,
): V9WorkspaceData {
  const connected = facts?.connection.state === "connected";
  const decisions: V9Decision[] = [];
  const tasks: V9Task[] = [];
  const deliverables: V9Deliverable[] = [];
  if (!connected) return { decisions, tasks, deliverables, isLiveBackend: false };

  if (view && Array.isArray(view.decisions)) {
    for (const d of view.decisions) {
      if (!d || typeof d.id !== "string") continue;
      const prompt = plainLine(text((d as { prompt?: unknown }).prompt));
      decisions.push({
        id: `live-dec-${d.id}`,
        remoteId: d.id,
        kind: d.approval ? "approval" : d.question ? "question" : undefined,
        title: d.approval ? "审批确认" : d.question ? "需要你回复" : "待定事项",
        summary: prompt || plainLine(view.text || ""),
        prompt,
        selected: "A",
        committed: d.pending ? null : "A",
        options: d.approval
          ? [
              { key: "A", label: "同意", note: "同意后继续执行。" },
              { key: "B", label: "拒绝", note: "拒绝后停止后续步骤。" },
            ]
          : d.question
            ? [
                { key: "A", label: "提交回复", note: "把你的回复交给工作台。" },
                { key: "B", label: "先放着", note: "稍后再回复。" },
              ]
            : [
                { key: "A", label: "同意", note: "同意后继续执行。" },
                { key: "B", label: "拒绝", note: "拒绝后停止后续步骤。" },
              ],
        clauses: [],
      });
    }
  }

  for (const w of facts.workspaces ?? []) {
    const current = view?.id === w.id ? view : undefined;
    const serving = current?.projectDelivery;
    const unverified = serving && !serving.verified && view?.status === "completed";
    const backendStatus = (w as { status?: string }).status;
    const status = commissioned && current ? progressLine(current)
      : commissioned && w.statusLabel === "本人已退回" ? w.statusLabel
      : commissioned && backendStatus === "completed" ? "打开任务核对交付和签收状态"
      : unverified ? "交付待核验" : w.statusLabel;
    tasks.push({
      id: `live-ws-${w.id}`,
      remoteId: w.id,
      title: w.title,
      execution: view?.id === w.id ? executionLines(view) : undefined,
      summary: status,
      status: status === "已完成" || status.startsWith("本人已退回") ? "done" : status.includes("待") ? "pending" : "doing",
      statusLabel: status,
      due: status,
      backendStatus: commissioned ? (current?.status ?? backendStatus) : unverified ? "checking" : backendStatus,
    });
  }

  if (view && (!commissioned || view.projectDelivery?.verified === true) &&
      (!view.projectOrder || (view.task_passed === true &&
      (!view.projectDelivery?.automatic || view.projectDelivery.verified)))) {
    deliverables.push({
      id: `live-del-${view.id}`,
      title: plainLine(view.text),
      summary: view.development?.commissioned ? progressLine(view) : focusSummary(view),
      metric: `${view.kernel.doneCount}/${view.kernel.unitCount}`,
      tag: "现场",
      sections: resultSections(view),
    });
  }

  return { decisions, tasks, deliverables, isLiveBackend: true };
}
