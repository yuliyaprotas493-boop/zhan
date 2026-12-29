import type { WorkbenchView } from "../workbenchFacts.ts";
import { summaryName } from "./orderProgress.ts";

type Delivery = NonNullable<WorkbenchView["projectDelivery"]>;
type Status = NonNullable<Delivery["learning"]>["status"];
type Action = "allow" | "stop";
type Request = { capsuleSha256: string; revision: string; action: Action };

const digest = (s: unknown): s is string => typeof s === "string" && /^[0-9a-f]{64}$/.test(s);

export function canCompare(view:WorkbenchView) {
  const d=view.projectDelivery;
  return !!(d?.verified && d.accepted && !d.rehearsal && !d.pending && !d.ownerReturn && !view.paused &&
    digest(view.capsuleIntegrity) && view.development?.engineerId==="local-text-editor" &&
    view.development.reviewerId==="local-text-auditor");
}

export function comparisonResult(view:WorkbenchView, value:unknown) {
  if (!canCompare(view) || !value || typeof value!=="object") return;
  const v=value as Record<string,unknown>;
  if (v.version!==1 || v.goalId!==view.id || v.capsuleSha256!==view.capsuleIntegrity ||
      ![v.changed,v.groups,v.inside,v.unchanged,v.outside].every(n=>typeof n==="number" &&
        Number.isSafeInteger(n) && n>=0 && n<=99)) return;
  const {changed,groups,inside,unchanged,outside}=v as Record<string,number>;
  if (v.status==="unavailable" && !groups && !inside && !unchanged && !outside)
    return "本次实改 "+changed+" 份。没有仍获准、又和本次改动有交集的历史联改记录，无法比较。";
  if (v.status!=="compared" || !inside || !groups || groups>8 || inside+outside!==changed ||
      inside+unchanged<2 || inside+unchanged>groups*4) return;
  return "本次实改 "+changed+" 份，其中 "+inside+" 份在 "+groups+" 组获准的历史联改记录里，"+
    outside+" 份在这些组以外。组内还有 "+unchanged+" 份本次未改。重复文件只算一次。";
}

export const reuseLabels: Record<Status, string> = {
  available: "还没有允许复用。",
  waiting: "已送独立审查，尚不能复用。",
  enabled: "已通过独立审查，允许复用。",
  disabled: "已停止复用，以后派工时不再参考。",
  rejected: "独立审查未通过，不能复用。",
};

export function reuseChoice(view?: WorkbenchView | null) {
  const state = view?.projectDelivery;
  const item = state?.learning;
  if (!view?.id || !digest(view.capsuleIntegrity) || view.status !== "completed" ||
      state?.accepted !== true || state.pending !== false || state.verified !== true ||
      state.releaseChanged || state.checkFailed || !item || !digest(item.revision) ||
      typeof item.status !== "string" || !Object.hasOwn(reuseLabels, item.status)) return null;
  const action: Action | null = item.status === "rejected" ? null :
    item.status === "enabled" || item.status === "waiting" ? "stop" : "allow";
  return {status: item.status, revision: item.revision, action, files: view.development?.commissioned === true};
}

export function reuseRequest(view: WorkbenchView, intent: string, revision?: string): Request | null {
  const choice = reuseChoice(view);
  if (!choice?.action || intent !== "project.learning." + choice.action || choice.revision !== revision) return null;
  return {capsuleSha256: view.capsuleIntegrity!, revision, action: choice.action};
}

export function reuseConfirmed(view: WorkbenchView | null, goal: string, request: Request) {
  if (!view || view.id !== goal || view.capsuleIntegrity !== request.capsuleSha256) return false;
  const next = reuseChoice(view);
  return !!next && (request.action === "stop" ? next.status === "disabled"
    : next.status === "waiting" || next.status === "enabled");
}

export function describeMethod(method: string, work?: Delivery["work"]) {
  return method.replace(/^hash 操作中/, "核对文件时，")
    .replace(/^index 操作中/, "生成" + summaryName(work) + "时，")
    .replace(/^replace 操作中/, "替换文件中的文字时，")
    .replace(/^stats 操作中/, "统计文字时，")
    .replace(/^concat 操作中/, "合并文件内容时，")
    .replace("按获准来源顺序构建隔离候选，再次独立核对输出摘要。", "按授权顺序在副本中处理，再独立核对结果的校验值。")
    .replace("优先使用已验证的备选材料，再次独立核对输出摘要。", "优先使用已验证的备选材料，再独立核对结果的校验值。");
}
