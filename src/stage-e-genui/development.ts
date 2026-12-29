import type { WorkbenchView } from "./workbenchFacts";
import { returnAvailable, returnTrail } from "./v9/ownerReturn.ts";

const engineer = "受托工程作者";
export const interruptedReview = "独审结果未知。原独审方已确认审阅中断，未取得原始答复。结论与实际用量未知，不会自动重发或交付。原单保留，可复核。";
export const commissionedCost = "主工作台没有模型调用或付费额度。工程作者和独审方的外部费用未知。";
export const textCost = "本机 Rust 程序施工，独立程序逐字复核。没有模型调用或外部费用。";
export const textInstruction = "例如，把“原词”改成“新词”。每张工单从开项原件开始，替换全部匹配。";

export type DevelopmentScope = { sources: number; files: number } & (
  { commissioned: true; orders: number; calls: 0; model: typeof engineer; localText?: true } |
  { commissioned?: false; calls: number; model: string }
);

function count(n: unknown, max: number): n is number {
  return typeof n === "number" && Number.isInteger(n) && n > 0 && n <= max;
}

// A malformed development listing must not fall back to unrestricted goal entry.
export function developmentScope(value: unknown): DevelopmentScope | undefined | null {
  if (value === undefined) return;
  if (!value || typeof value !== "object") return null;
  const { sources, files, commissioned, orders, calls, model, localText } = value as Record<string, unknown>;
  if (localText !== undefined && (commissioned !== true || localText !== true)) return null;
  if (!count(sources, 99) || !count(files, Math.min(sources, 4))) return null;
  if (commissioned === true) {
    return model === engineer && calls === 0 && count(orders, 64)
      ? { sources, files, commissioned, orders, calls, model, ...(localText === true ? {localText} : {}) } : null;
  }
  return (commissioned === undefined || commissioned === false) && orders === undefined &&
    typeof model === "string" && model.trim() && model !== engineer && count(calls, 64)
    ? { sources, files, model, calls } : null;
}

export function matchesDevelopment(scope: DevelopmentScope | undefined, view: WorkbenchView) {
  const change = view.development;
  const decision = view.projectDelivery?.ownerReturn;
  if (change?.trialSourceCount !== undefined && (!scope?.commissioned || !view.projectDelivery?.verified ||
      change.trialSourceCount !== scope.sources)) return false;
  if (!scope?.commissioned && (decision !== undefined || change?.returnOf !== undefined)) return false;
  if (!scope) return change === undefined;
  if (!change || change.model !== scope.model || !Array.isArray(change.calls) ||
      !Array.isArray(change.roles) || typeof change.original !== "string" ||
      typeof change.summary !== "string" || !count(change.attempt, 2)) return false;
  if (change.unresolvedReview !== undefined && (!scope.commissioned || scope.localText ||
      !validInterruption(change, view) ||
      view.projectDelivery?.verified || view.projectDelivery?.accepted || view.projectDelivery?.pending)) return false;
  // Both modes can start with an empty history. Only the explicit grant identifies the author.
  if (!scope.commissioned) return (change.commissioned === undefined || change.commissioned === false) &&
    (!change.paths?.length && !view.projectDelivery?.verified || change.calls.length > 0);
  const state = view.projectDelivery;
  if (change.commissioned !== true || change.calls.length || !state || typeof state.verified !== "boolean" ||
      typeof state.accepted !== "boolean" || typeof state.rehearsal !== "boolean") return false;
  if (scope.localText ? (change.engineerId !== "local-text-editor" || change.reviewerId !== "local-text-auditor" ||
      change.reviewEngine !== undefined || state.rehearsal) :
      (change.engineerId === "local-text-editor" || change.reviewerId === "local-text-auditor")) return false;
  if (change.returnOf !== undefined && !returnTrail(view)?.previous) return false;
  if (decision !== undefined) {
    if (!decision || state.accepted || state.rehearsal || state.pending || state.learning) return false;
    if (decision.status === "available") {
      const remaining = returnAvailable(view);
      if (remaining === null || remaining >= scope.orders) return false;
    } else {
      const trail = returnTrail(view);
      if (decision.status !== "returned" || !trail?.returned || !Number.isFinite(Date.parse(decision.at)) ||
          (decision.nextGoal !== undefined && !trail.nextGoal)) return false;
    }
  }
  if (!state.verified) return !state.accepted && change.phase !== "delivery";
  return change.phase === "delivery" && view.status === "completed" && view.task_passed === true &&
    view.integrity_passed === true && !state.releaseChanged && !state.checkFailed &&
    !!view.capsuleIntegrity && view.deliverable?.present === true && !!view.deliverable.change;
}

type Change = NonNullable<WorkbenchView["development"]>;
type ReviewUsage = NonNullable<Change["reviewUsage"]>[number];

// An interruption is a report about the current attempt, never a usage receipt or a verdict.
// Only an earlier request for revision and its own accounting can accompany it.
function validInterruption(change: Change, view?: WorkbenchView) {
  const status = change.phase === "trial" ? "running" : change.phase;
  if (!["trial", "paused", "blocked"].includes(change.phase) || change.reviewEngine !== "qwen3-4b") return false;
  // A stop takes priority even if the project had already been paused.
  if (view && (view.status !== status || (status !== "blocked" && view.paused !== (status === "paused")))) return false;
  const report = change.unresolvedReview;
  const {roundReviews: reviews = [], reviewUsage: usage = []} = change;
  return !!report && Object.keys(report).length === 1 && Object.hasOwn(report, "attempt") &&
    count(report.attempt, 2) && report.attempt === change.attempt && change.commissioned === true &&
    change.insufficientReview === undefined && change.nonconformingReview === undefined && change.review === undefined &&
    Array.isArray(reviews) && reviews.length === report.attempt - 1 &&
    reviews.every(row => row?.attempt === 1 && row.decision === "revise") &&
    Array.isArray(usage) && usage.length <= reviews.length && usage.every(row => row?.attempt === 1 &&
      validUsage(row) && row.calls > 0 && row.prompt >= row.calls && row.completion >= row.calls &&
      (row.supplemental === undefined || (row.supplemental === true && row.calls >= 3)));
}

function identity(id?: string) {
  return typeof id === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,95}$/.test(id) ? id : undefined;
}

function validUsage(row: ReviewUsage) {
  const { calls, prompt, completion, total, elapsedMs } = row;
  if (row.addendum !== undefined && (row.addendum !== true || row.supplemental || calls !== 2)) return false;
  return row.engine === "qwen3-4b" && [calls, prompt, completion, total, elapsedMs].every(
    n => Number.isSafeInteger(n) && n >= 0) && total === prompt + completion && (calls > 0 || total === 0);
}

// The review program has its own budget. Never merge these records into the workbench's model calls.
export function commissionedRecords(change: Change): string[] {
  if (change.commissioned !== true) return [];
  const lines: string[] = [];
  const author = identity(change.engineerId);
  const reviewer = identity(change.reviewerId);
  if (author && reviewer && author.toLowerCase() === reviewer.toLowerCase()) return ["工程作者和独审方的身份需核对。"];
  if (author) lines.push((author === "local-text-editor" ? "施工程序　" : "受托工程作者　") + author);
  if (reviewer) lines.push("独审程序　" + reviewer);

  const interrupted = change.unresolvedReview !== undefined;
  if (interrupted && !validInterruption(change)) return [...lines, "独审记录与中断声明不符，需复核。"];
  const usage = Array.isArray(change.reviewUsage) ? change.reviewUsage : [];
  if (!change.reviewEngine && !usage.length) return lines;
  if ((change.reviewEngine ?? usage[0]?.engine) !== "qwen3-4b" || !count(change.attempt, 2)) {
    return [...lines, "独审模型和用量需核对。"];
  }
  lines.push(interrupted ? "独审端配置了本机模型 Qwen3-4B。仅列已签署并核对的用量。"
    : "独审端单独核算本机模型 Qwen3-4B 的用量，付费上限为零。仅列已签署并核对的记录。");
  for (let attempt = 1; attempt <= change.attempt; attempt++) {
    if (change.unresolvedReview?.attempt === attempt) {
      lines.push(`第 ${attempt} 版${interruptedReview}`);
      continue;
    }
    const rows = usage.filter(row => row?.attempt === attempt);
    const decisions = change.roundReviews?.filter(review => review.attempt === attempt) ?? [];
    const hold = change.insufficientReview;
    const pending = hold?.attempt === attempt && attempt === change.attempt && typeof hold.contextReview === "boolean";
    const unusable = change.nonconformingReview?.attempt === attempt;
    const signed = unusable
      ? attempt === change.attempt && !hold && !decisions.length && rows[0]?.calls === 1 && !rows[0].supplemental
      : pending ? decisions.length === 0 : decisions.length === 1;
    const version = "第 " + attempt + " 版独审";
    if (rows.length !== 1 || !signed || !validUsage(rows[0])) {
      lines.push(version + (rows.length ? "用量需核对。" : "用量未知。"));
      continue;
    }
    const { calls, prompt, completion, total, elapsedMs } = rows[0];
    lines.push(`${version}调用 ${calls} 次，共 ${total} 个词元（输入 ${prompt}，输出 ${completion}），用时 ${elapsedMs / 1000} 秒。`);
    if (rows[0].supplemental === true) lines.push("已合计原分片审阅与一次整包复核的用量。");
    if (rows[0].addendum === true) lines.push("已合计原答复和一次补证审阅的用量。原答复超长，未用于裁决。");
    if (pending) lines.push("回执已核对，独审证据不足。这份记录不能用于交付。");
    if (unusable) lines.push(change.nonconformingReview?.pending
      ? "首审答复超长。上方仅含首审用量，补证审阅用量待核对。"
      : "已核实这次调用的用量。答复超长，未形成独审结论。");
  }
  return lines;
}
