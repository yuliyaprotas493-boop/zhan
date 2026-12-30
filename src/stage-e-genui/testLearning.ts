/** Data-only UI contract checks. No service, signed record, model, or action. */
import type { WorkbenchView } from "./workbenchFacts.ts";
import { canCompare, describeMethod, followupRequest, followupResult, reuseChoice, reuseConfirmed, reuseEvidence, reuseRequest, reuseSummary } from "./v9/learning.ts";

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
for (const action of ["allow", "stop"]) check(!submit("rejected", action) && !submit("blocked",action));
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
const confirmed = {
  version:1, goalId:"first", capsuleSha256, revision, verdict:"confirmed", signer:"project",
  custodian:"保管席", reviewer:"复核席", termStartMs:1000, confirmedMs:2000,
  keyTag:"1".repeat(12), candidateTag:"2".repeat(12), receiptTag:"3".repeat(12), requestTag:"4".repeat(12),
};
const withReview = (status:string, fields = {}) => view(status, {learningEvidence:{...confirmed,...fields}});
check(!reuseEvidence(view("enabled")));
check(reuseEvidence(withReview("enabled"))?.confirmedMs === 2000);
check(reuseEvidence(withReview("disabled"))?.confirmedMs === 2000);
check(reuseChoice(withReview("disabled"))?.action === "allow");
check(reuseEvidence(withReview("waiting",{verdict:"waiting",confirmedMs:undefined}))?.verdict === "waiting");
check(reuseEvidence(withReview("disabled",{verdict:"unverified",confirmedMs:undefined}))?.verdict === "unverified");
check(reuseEvidence(withReview("rejected",{verdict:"rejected",confirmedMs:undefined}))?.verdict === "rejected");
check(reuseEvidence(withReview("available",{verdict:"unasked",requestTag:undefined,confirmedMs:undefined}))?.verdict === "unasked");
for (const state of ["waiting","available","rejected"]) check(!reuseEvidence(withReview(state)));
for (const bad of [{version:2},{goalId:"other"},{capsuleSha256:revision},{revision:capsuleSha256},
  {termStartMs:2100},{confirmedMs:undefined},{confirmedMs:NaN},{keyTag:revision},{receiptTag:"???"},
  {requestTag:undefined},{candidateTag:"原话"},{custodian:""},{reviewer:"\n"},{verdict:"waiting"},
  {files:3},{priorGroups:1},{signer:"text"}]) {
  const current = withReview("enabled",bad);
  check(!reuseEvidence(current) && reuseChoice(current)?.action === "stop");
}
const local = (patch = {}) => ({...withReview("enabled",{files:2,priorGroups:1,signer:"text",...patch}),
  development:{commissioned:true, engineerId:"local-text-editor", reviewerId:"local-text-auditor"}}) as WorkbenchView;
check(reuseEvidence(local())?.priorGroups === 1);
check(followupRequest(local())?.revision===revision && !followupRequest(local({requestTag:undefined})));
const measured={version:1,goalId:"first",revision,capsuleSha256,sampled:5,complete:1,partial:1,none:2,unavailable:1};
check(followupResult(local(),measured)?.includes("另有 1 单")===true);
for (const patch of [{sampled:6,none:3},{revision:capsuleSha256},{capsuleSha256:revision},{sampled:4},{goalId:"else"},
  {complete:-1,partial:3},{none:2.5,partial:0.5},{unavailable:true},{complete:NaN},{extra:""}])
  check(!followupResult(local(),{...measured,...patch}));
check(!followupResult({...local(),paused:true},measured));
const changed=local();
check(!followupResult({...changed,projectDelivery:{...changed.projectDelivery!,learning:{revision,status:"disabled"}}},measured));
check(followupResult(local(),{...measured,sampled:0,complete:0,none:0,partial:0,unavailable:0})?.includes("暂时没有")===true);
const retracted={verdict:"retracted",retractedMs:3000,retractionTag:"5".repeat(12)};
const history=(extra={},fields={})=>view("blocked",{rehearsal:false,
  learningEvidence:{...confirmed,...retracted,...extra},...fields});
check(reuseSummary(history()).includes("已正式撤回") && reuseChoice(history())?.action===null);
check(reuseEvidence(history())?.retractedMs===3000);
check(!reuseConfirmed(history(),"first",submit("waiting","stop")!));
check(!reuseConfirmed(history(),"first",submit("disabled","allow")!));
check(!reuseEvidence(withReview("disabled",retracted)) && !reuseEvidence(withReview("enabled",retracted)));
check(!reuseEvidence(withReview("enabled",{retractionTag:retracted.retractionTag})));
check(!reuseEvidence(withReview("disabled",{retractedMs:3000})));
for(const patch of [{retractionTag:undefined},{retractionTag:"不应展示"},{retractedMs:1999},{retractedMs:NaN},
  {confirmedMs:undefined},{confirmedMs:0},{goalId:"wrong"},{capsuleSha256:revision},{verdict:"confirmed"}]) {
  check(!reuseEvidence(history(patch)) && reuseSummary(history(patch)).includes("核对不足"));
}
for (const invalid of [view("blocked"),history({},{rehearsal:true}),{...history(),paused:true}]) {
  check(!reuseEvidence(invalid) && !reuseChoice(invalid)?.action && reuseSummary(invalid).includes("核对不足"));
}
const withdrawnFiles={...history({files:2,priorGroups:1,signer:"text"}),development:local().development};
check(reuseEvidence(withdrawnFiles)?.priorGroups===1 && !canCompare(withdrawnFiles));
for (const bad of [{files:1},{files:5},{files:"2"},{priorGroups:9},{priorGroups:-1},{priorGroups:0.2},{signer:"project"}])
  check(!reuseEvidence(local(bad)));
console.log("PASS explicit permission, status transitions, task and revision boundaries, five operation labels");
