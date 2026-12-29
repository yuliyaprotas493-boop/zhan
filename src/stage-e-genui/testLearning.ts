/** Data-only UI contract checks. No service, signed record, model, or action. */
import type { WorkbenchView } from "./workbenchFacts.ts";
import { describeMethod, reuseChoice, reuseConfirmed, reuseRequest } from "./v9/learning.ts";

function check(ok: boolean) {
  if (!ok) throw new Error("复用权限或经验显示与记录不符");
}

const revision = "a".repeat(64);
const capsuleSha256 = "1".repeat(64);
const view = (status: string, patch = {}, rev = revision) => ({
  id: "first", status: "completed", capsuleIntegrity: capsuleSha256,
  projectDelivery: {accepted: true, verified: true, pending: false, learning: {status, revision: rev}, ...patch},
}) as WorkbenchView;
const submit = (s: string, action: string) => reuseRequest(view(s), "project.learning." + action, revision);

for (const s of ["available", "disabled", "waiting", "enabled"]) {
  const action = ["available", "disabled"].includes(s) ? "allow" : "stop";
  const body = submit(s, action);
  check(JSON.stringify(body) === JSON.stringify({capsuleSha256, revision, action}));
  check(submit(s, action === "allow" ? "stop" : "allow") === null);
  for (const next of ["waiting", "enabled", "disabled", "available", "rejected"]) {
    const result = view(next, {}, "c".repeat(64));
    check(reuseConfirmed(result, "first", body!) ===
      (action === "allow" ? ["waiting", "enabled"].includes(next) : next === "disabled"));
    check(!reuseConfirmed(result, "second", body!));
    check(!reuseConfirmed({...result, capsuleIntegrity: "2".repeat(64)}, "first", body!));
  }
}
check(reuseChoice(view("rejected"))?.action === null);
check(reuseChoice(view("enabled"))?.files === false);
const handoff = {...view("waiting"), development: {commissioned: true}} as WorkbenchView;
check(reuseChoice(handoff)?.files === true);
check(reuseChoice(handoff)?.action === "stop");
for (const action of ["allow", "stop"]) check(!submit("rejected", action));
for (const fields of [{accepted: false}, {verified: false}, {pending: true}, {pending: undefined},
  {checkFailed: true}, {releaseChanged: true}, {learning: undefined}]) {
  check(!reuseChoice(view("available", fields)));
}
for (const bad of [revision.toUpperCase(), "h".repeat(64), revision.slice(1), revision + "\n"]) {
  check(!reuseChoice(view("available", {}, bad)));
}
check(!reuseChoice(view("unknown")) && !reuseChoice(view("constructor")) && !reuseChoice(null));
check(!reuseRequest(view("available"), "project.learning.allow", "d".repeat(64)));
check(!reuseRequest(view("available"), "project.accept", revision));
for (const op of ["replace", "hash", "stats", "concat", "index"]) {
  const s = describeMethod(op + " 操作中按获准来源顺序构建隔离候选，再次独立核对输出摘要。");
  check(!s.includes(op) && s.includes("按授权顺序") && s.includes("独立核对"));
}
check(describeMethod("只改选中的位置。") === "只改选中的位置。");
console.log("PASS explicit permission, status transitions, task and revision boundaries, five operation labels");
