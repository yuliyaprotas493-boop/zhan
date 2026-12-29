import type { WorkbenchView } from "../workbenchFacts";
import type { V9Task } from "./types";
import { plainLine, searchText } from "./plainText.ts";
import { summaryName } from "./orderProgress.ts";

export const queueLabels = [
  "待核对", "等你决定", "等待审核", "已暂停", "排队中", "办理中", "交付核对", "状态待确认", "已完成", "已结束",
] as const;
type QueueLabel = typeof queueLabels[number];
type TaskView = Pick<WorkbenchView, "id" | "statusLabel" | "development" | "projectDelivery" | "paused"> &
  { executionFacts?: unknown };

const record = (x: unknown): Record<string, unknown> => x && typeof x === "object" && !Array.isArray(x) ? x as Record<string, unknown> : {};
const text = (x: unknown) => typeof x === "string" ? x : "";

// The workspace listing has no owner. Resolve only the matching open goal's public name.
function ownerName(view?: TaskView) {
  if (!view) return "";
  const owner = text(record(view.executionFacts).owner);
  if (!owner || owner === "执行者待核") return "";
  const member = view.projectDelivery?.participants?.find(p => p.id === owner && p.receipts > 0);
  return plainLine(member?.name || (/[一-龥]/.test(owner) ? owner : ""));
}

function queueLabel(task: V9Task, commissioned: boolean, view?: TaskView): QueueLabel {
  const status = task.backendStatus;
  const label = view?.statusLabel || task.statusLabel || "";
  const delivery = view?.projectDelivery;
  const change = view?.development;
  if (status === "paused" || status === "paused_by_authority" || view?.paused) return "已暂停";
  if (status === "needs_reconcile" ||
      ["需要核对","需核对运行条件","独审结果未知","独审材料需核对","独审证据不足","独审答复超长"].includes(label) ||
      delivery?.attention || delivery?.releaseChanged || delivery?.checkFailed || delivery?.work?.unsettled ||
      change?.unresolvedReview || change?.insufficientReview || change?.nonconformingReview) return "待核对";
  if (status === "blocked" || status === "rejected" || status === "revoked_by_authority") return "已结束";
  if (status === "checking") return "交付核对";
  if (status === "completed" || label === "已完成") return commissioned ? "交付核对" : "已完成";
  if (status === "awaiting_decision") return "等你决定";
  if (status === "awaiting_review" || change?.phase === "trial" ||
      ["等待独审结果","等待独审回执","等待补证审阅回执","等待整包复核回执","接收独审回件","等待独审材料",
       "独审方已接件，等待实测"].includes(label)) return "等待审核";
  if (change?.phase === "queued" || label === "等待本机算力") return "排队中";
  if (status === "running") return "办理中";
  return "状态待确认";
}

export function taskRow(task: V9Task, commissioned: boolean, active?: TaskView | null) {
  const view = active && task.remoteId === active.id ? active : undefined;
  const queue = queueLabel(task, commissioned, view);
  // A completed work unit does not establish verification, delivery or acceptance.
  const section = task.backendStatus === "completed" || task.statusLabel === "已完成"
    ? commissioned ? "交付核对" : "已完成"
    : queue === "已结束" ? "已结束" : "未完成";
  return { task, queue, section, owner: ownerName(view), title: plainLine(task.title) || "查看任务" };
}

export type TaskRow = ReturnType<typeof taskRow>;
export type Filters = { query: string; owner: string; status: string };

export function filterTasks(rows: TaskRow[], filters: Filters, project: string) {
  const query = searchText(filters.query);
  return rows.filter(row =>
    (!filters.status || filters.status === row.queue) &&
    (!filters.owner || filters.owner === (row.owner || "姓名待核")) &&
    (!query || [project, row.title, row.owner, row.queue, row.task.summary]
      .some(value => searchText(plainLine(value)).includes(query))));
}

const states = new Map([
  ["pending", "待执行"], ["running", "执行中"], ["done", "已完成"],
  ["failed", "失败"], ["unknown", "结果不明"], ["cancelled", "已取消"],
]);

export type TaskStep = {
  title: string; status: string; upstream: number[]; downstream: number[];
  missing: number; reported: boolean;
};

/** Only kernel.units[].dependsOn establishes an edge. Wave order and similar titles don't. */
export function taskSteps(units: unknown, work?: NonNullable<WorkbenchView["projectDelivery"]>["work"]) {
  if (!Array.isArray(units)) return [];
  const source = units.map(record);
  const byId = new Map<string, number>();
  const steps: TaskStep[] = source.map((unit, i) => {
    const id = text(unit.id);
    if (id) byId.set(id, byId.has(id) ? -1 : i);
    const name = plainLine(text(unit.purpose));
    const title = name === "项目材料处理 hash" ? `核验第 ${i + 1} 份文件` :
      name === "项目材料处理 index" ? "生成" + summaryName(work) : name || "未提供步骤名称";
    return { title, status: states.get(text(unit.state)) || "状态待确认", upstream: [], downstream: [],
      reported: Array.isArray(unit.dependsOn), missing: 0 };
  });
  source.forEach((unit, i) => {
    if (!Array.isArray(unit.dependsOn)) return;
    for (const id of new Set(unit.dependsOn)) {
      const target = byId.get(text(id));
      if (target === undefined || target < 0 || target === i) steps[i].missing++;
      else {
        steps[i].upstream.push(target);
        steps[target].downstream.push(i);
      }
    }
  });
  return steps;
}
