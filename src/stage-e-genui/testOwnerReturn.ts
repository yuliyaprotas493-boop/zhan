/** Isolated view data only. Never submit an order from a contract check. */
import type { WorkbenchView } from "./workbenchFacts.ts";
import { returnAvailable, returnTrail, validReturnReason } from "./v9/ownerReturn.ts";

function check(ok: boolean) {
  if (!ok) throw new Error("试用反馈、权限或前后单关联与记录不符");
}

const id = "g-2222222222";
const previous = "g-1111111111";
const nextGoal = "g-3333333333";
const reason = "  第一行\r\n\t第二行　";
const change = {commissioned: true, returnOf: {goal: previous, reason}};
const returned = {status: "returned", reason, at: "2026-12-28T09:00:00Z", nextGoal};
const available = {status: "available", remaining: 1};
const view = (state = {}, fields = {}) => ({
  id, status: "completed", paused: false, capsuleIntegrity: "a".repeat(64),
  development: change, projectDelivery: {accepted: false, verified: true, rehearsal: false,
    ownerReturn: available, ...state}, ...fields,
}) as unknown as WorkbenchView;

for (const text of [reason, "好", "𠮷".repeat(480), "🐼".repeat(478) + "先看"]) check(validReturnReason(text));
for (const text of [undefined, null, false, 1, "", " \t\n　", "𠮷".repeat(481), "好".repeat(480) + " ",
  "前\0后", "a\x1F", "b\x7F", "c\x80", "d\x9F", "\uD800", "\uDC00"]) check(!validReturnReason(text));

check(returnAvailable(view()) === 1);
check(returnAvailable(view({ownerReturn: {...available, remaining: 0}})) === 0);
for (const remaining of [-1, 0.5, true, "1", Number.NaN, Infinity]) {
  check(returnAvailable(view({ownerReturn: {...available, remaining}})) === null);
}
for (const state of [{accepted: true}, {accepted: undefined}, {rehearsal: true}, {verified: false},
  {pending: true}, {checkFailed: true}, {releaseChanged: true}, {ownerReturn: returned}, {ownerReturn: undefined}]) {
  check(returnAvailable(view(state)) === null);
}
for (const fields of [{status: "running"}, {paused: true}, {capsuleIntegrity: undefined}, {id: "bad"},
  {development: undefined}, {development: {...change, commissioned: false}}]) {
  check(returnAvailable(view({}, fields)) === null);
}

const trail = returnTrail(view({ownerReturn: returned}));
check(trail?.nextGoal === nextGoal && trail.previous?.goal === previous && trail.returned?.reason === reason);
check(returnTrail(view({}, {status: "running", projectDelivery: undefined}))?.previous?.reason === reason);
check(!returnTrail(view({ownerReturn: returned}, {development: {commissioned: false}})));
check(!returnTrail(view({ownerReturn: returned}, {development: {commissioned: true}}))?.previous);
for (const target of [undefined, previous, id, "other", "g-0000000000/../"]) {
  check(!returnTrail(view({ownerReturn: {...returned, nextGoal: target}}))?.nextGoal);
}
console.log("PASS 试用反馈原文、长度、退回条件、零额度与前后单关联");
