import type { WorkbenchView } from "../workbenchFacts.ts";

export function validReturnReason(reason: unknown): reason is string {
  // Count Unicode code points, not UTF-16 code units. Preserve the original input.
  return typeof reason === "string" && !!reason.trim() && reason.length <= 960 &&
    [...reason].length <= 480 && !/[\p{Cc}\p{Cs}]/u.test(reason.replace(/[\r\n\t]/g, ""));
}

function goal(value: unknown): value is string {
  return typeof value === "string" && /^g-[0-9a-f]{10}$/.test(value);
}

export function returnAvailable(view?: WorkbenchView | null): number | null {
  const state = view?.projectDelivery;
  const choice = state?.ownerReturn;
  if (!view || !goal(view.id) || view.development?.commissioned !== true ||
      view.status !== "completed" || view.paused || typeof view.capsuleIntegrity !== "string" ||
      !/^[0-9a-f]{64}$/.test(view.capsuleIntegrity) || state?.verified !== true ||
      state.accepted !== false || state.rehearsal !== false || state.pending ||
      state.checkFailed || state.releaseChanged || choice?.status !== "available" ||
      !Number.isSafeInteger(choice.remaining) || choice.remaining < 0) return null;
  return choice.remaining;
}

export function returnTrail(view: WorkbenchView) {
  if (view.development?.commissioned !== true || !goal(view.id)) return null;
  const from = view.development.returnOf;
  const item = view.projectDelivery?.ownerReturn;
  const previous = from && goal(from.goal) && from.goal !== view.id && validReturnReason(from.reason)
    ? from : undefined;
  const returned = item?.status === "returned" && validReturnReason(item.reason) ? item : undefined;
  const next = returned?.nextGoal;
  const nextGoal = goal(next) && next !== view.id && next !== previous?.goal ? next : undefined;
  return previous || returned ? { previous, returned, nextGoal } : null;
}
