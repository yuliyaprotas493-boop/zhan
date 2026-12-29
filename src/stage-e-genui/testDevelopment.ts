/** Node 24. Pure V9 projection fixtures, no author, service or submission. */
import type { WorkbenchFacts, WorkbenchView } from "./workbenchFacts.ts";
import { commissionedRecords, developmentScope, matchesDevelopment } from "./development.ts";
import { readCost } from "./structuredRead.ts";
import { adaptFactsToV9 } from "./v9/adapters.ts";

function check(ok: boolean, note: string) {
  if (!ok) throw new Error(note);
}

const listing = { commissioned: true, orders: 1, sources: 8, files: 4, model: "受托工程作者", calls: 0 };
const local = { sources: 8, files: 4, model: "测试模型", calls: 6 };
const scope = developmentScope(listing);
const old = developmentScope(local);
if (!scope?.commissioned || !old || old.commissioned) throw new Error("研发方式解析错误");
check(developmentScope(undefined) === undefined, "普通项目");
for (const patch of [{orders: 0}, {orders: 65}, {orders: 1.5}, {calls: 1}, {model: local.model},
  {commissioned: "true"}, {commissioned: undefined}, {files: 5}, {sources: 3}]) {
  check(developmentScope({...listing, ...patch}) === null, "不一致的委托范围");
}
check(developmentScope({...local, calls: 0}) === null && developmentScope({...local, model: ""}) === null, "缺少本机模型授权");

const change = { commissioned: true, calls: [], model: listing.model, roles: [], original: "本次原话",
  phase: "preparing", summary: "等待签署的修改。", attempt: 1 };
const state = { verified: false, accepted: false, rehearsal: false, automatic: true };
const view = { id: "one", text: change.original, projectDelivery: state, projectOrder: true,
  development: change, status: "running", paused: false, statusLabel: "正在准备修改", kernel: {}, costLabel: "本机执行，零费用",
  costBasis: "local_zero_cost", executionFacts: {} } as unknown as WorkbenchView;
const facts = { connection: {state: "connected"}, workspaces: ["one", "two"].map(id =>
  ({id, title: id, status: "completed", statusLabel: "已完成"})) } as unknown as WorkbenchFacts;
check(matchesDevelopment(scope, view), "等待工程回件");
const call = {name: "甲", settled: true, status: "succeeded", tokens: 6};
check(!matchesDevelopment(scope, {...view, development: {...change, calls: [call]}}), "工程回件混入模型调用");
const modelChange = {...change, model: local.model, commissioned: undefined, paths: ["file.ts"]};
check(!matchesDevelopment(old, {...view, development: modelChange}), "缺少模型回执的修改");
check(matchesDevelopment(old, {...view, development: {...modelChange, calls: [call]}}), "保留模型回执");
check(readCost(view).label.includes("外部费用未知") && !readCost(view).amount, "不能推断免费");
const pending = adaptFactsToV9(facts, {...view, status: "completed", development: {
  ...change, phase: "verification", summary: "正在核对最终版本和结算。"}});
check(!pending.deliverables.length && pending.tasks.every(t => t.status !== "done" && t.summary !== "已完成"),
  "仅完成施工的任务和未打开的任务不能宣称已交付");
const manual = {...view, status: "completed", task_passed: true, projectDelivery: {...state, automatic: false}};
check(!adaptFactsToV9(facts, manual).deliverables.length, "手动核验前不能交付");
const verified = {...view, status: "completed", task_passed: true, integrity_passed: true,
  capsuleIntegrity: "a".repeat(64), projectDelivery: {...state, verified: true},
  development: {...change, phase: "delivery", summary: "可查看修改与回退文件。"},
  deliverable: {present: true, path: "example", text: "", change: {trial: "b".repeat(64), forward: "+a", reverse: "-a"}}};
check(matchesDevelopment(scope, verified), "可下载");
check(!matchesDevelopment(scope, {...verified, integrity_passed: false}), "完整性核验冲突");
check(!matchesDevelopment(scope, {...verified, projectDelivery: {...state, accepted: true}}), "签收不能代替核验");
const delivered = adaptFactsToV9(facts, verified);
check(delivered.deliverables[0]?.summary.includes("签收") && !JSON.stringify(delivered).includes("零费用"),
  "已交付仍需本人签收");
const decision = {status: "returned" as const, reason: "缺少错误说明", at: "2026-12-28T19:00:00+00:00",
  nextGoal: "g-2222222222"};
const returned = {...verified, id: "g-1111111111", projectDelivery: {...verified.projectDelivery, ownerReturn: decision}};
const validScope = developmentScope({...listing, orders: 2});
if (!validScope?.commissioned) throw new Error("缺少二次修改额度");
check(matchesDevelopment(validScope, returned), "已退回原单");
check(adaptFactsToV9(facts, returned).deliverables[0].summary.includes("已退回"), "历史交付显示退回");
check(!matchesDevelopment(validScope, {...returned,projectDelivery:{...returned.projectDelivery,accepted:true}}),
  "本人退回不可同时签收");
for (const invalid of [{nextGoal:returned.id},{at:"未知"},{reason:"  "},{nextGoal:"../other"}]) {
  check(!matchesDevelopment(validScope,{...returned,projectDelivery:{...returned.projectDelivery,
    ownerReturn:{...decision,...invalid}}}), "拒绝冲突的本人退回记录");
}
const offered = {...returned, projectDelivery: {...returned.projectDelivery, ownerReturn:{status:"available" as const, remaining:1}}};
check(matchesDevelopment(validScope, offered) && !matchesDevelopment(scope, offered), "额度必须扣除当前委托");
check(!matchesDevelopment(validScope, {...returned, development:{...returned.development,
  returnOf: {goal:decision.nextGoal,reason:"修改"}}}), "交接不能逆向回环");
console.log("PASS commissioned and local model scope, call records, delivery checks, cost and acceptance");

type Change = NonNullable<WorkbenchView["development"]>;
const named = { ...change, engineerId: "author-01", reviewerId: "review-02" };
const usage = { attempt: 1, calls: 3, prompt: 103, completion: 22, total: 125, elapsedMs: 1203,
  engine: "qwen3-4b" as const };
const second = { ...usage, attempt: 2, calls: 2, prompt: 5, completion: 8, total: 13, elapsedMs: 25 };
const configured: Change = { ...named, reviewEngine: usage.engine };
const firstReview = { attempt: 1, decision: "revise" as const, reason: "退回" };
const both: Change = { ...configured, attempt: 2, roundReviews: [firstReview,
  { attempt: 2, decision: "pass", reason: "通过" }], reviewUsage: [second, usage] };
const records = (data: Change) => commissionedRecords(data).join("\n");
check(!records(change) && !records({ ...both, commissioned: false }), "旧协议不虚构独审程序或用量");
check(records(named).includes(named.engineerId) && records(named).includes(named.reviewerId) &&
  !records(named).includes("Qwen"), "有身份不等于配置了模型");
check(records(configured).includes("Qwen3-4B") && records(configured).includes("用量未知") &&
  !records(configured).includes("调用"), "配置或缺失回执不能推算用量");
const lines = records(both);
check(lines.includes("第 1 版独审调用 3 次，共 125 个词元（输入 103，输出 22），用时 1.203 秒") &&
  lines.includes("第 2 版独审调用 2 次，共 13 个词元（输入 5，输出 8），用时 0.025 秒") &&
  lines.indexOf("第 1 版") < lines.indexOf("第 2 版"), "逐版显示已核对的独审记录");
const partial = records({ ...both, roundReviews: [firstReview], reviewUsage: [usage] });
check(partial.includes("125 个词元") && partial.includes("第 2 版独审用量未知"), "返工中保留已核对的上一版用量");
check(!records({ ...both, roundReviews: [firstReview] }).includes("13 个词元"), "不展示与签署轮次冲突的用量");
check(!records({ ...both, reviewUsage: [usage, usage] }).includes("125 个词元"), "同一轮重复记录待核对");
check(!records({ ...configured, reviewUsage: [usage] }).includes("125 个词元"), "孤立的用量没有签署依据");
const metered: Change = { ...configured, attempt: 1, nonconformingReview: { attempt: 1 },
  reviewUsage: [{ ...usage, calls: 1 }] };
check(records(metered).includes("125 个词元") && records(metered).includes("未形成独审结论"), "无有效结论也可独立核账");
const withAddendum: Change = { ...both, reviewUsage: [usage, { ...second, addendum: true }] };
check(records(withAddendum).includes("一次补证审阅"), "分开显示补证和旧版联合审阅");
check(records({ ...metered, nonconformingReview: {attempt:1, pending:true} }).includes("仅含首审用量"), "未收齐时不得计两次");
check(!records({ ...both, reviewUsage: [{ ...second, addendum:true, supplemental:true }] }).includes("13 个词元"),
  "两条补充路径不能混用");
for (const other of [{ roundReviews: [firstReview] }, { insufficientReview: { attempt: 1, contextReview: false } },
  { reviewUsage: [usage] }, { reviewUsage: [{ ...usage, calls: 1, supplemental: true }] }]) {
  check(!records({ ...metered, ...other }).includes("125 个词元"), "独立核账不得与决定、其他调用或补审混用");
}
const held: Change = { ...configured, attempt: 1, insufficientReview: {attempt:1, contextReview:true}, reviewUsage:[usage] };
check(records(held).includes("125 个词元") && records(held).includes("证据不足"), "未能判定时核账，不能宣称通过");
check(!records({...held,roundReviews:[firstReview]}).includes("125 个词元"), "同一版结论冲突");
check(records({...both,reviewUsage:[{...usage,supplemental:true},second]}).includes("一次整包复核"),"两次审阅合并计量");
for (const patch of [{ attempt: 3 }, { calls: -1 }, { calls: 0 }, { prompt: 2.5 }, { completion: -1 },
  { elapsedMs: NaN }, { total: 999 }, { calls: 2 ** 53 }, { engine: "other" }]) {
  const data = { ...both, reviewUsage: [{ ...usage, ...patch }] } as Change;
  check(!records(data).includes("个词元"), "不一致的回件不能计入用量");
}
check(!records({ ...named, engineerId: "/tmp/private", reviewerId: "private\nreview" }).includes("private") &&
  !records({ ...both, reviewerId: "AUTHOR-01" }).includes("个词元"), "只显示有效并独立的程序身份");
const reviewed = { ...view, development: both };
const cost = readCost(reviewed);
check(matchesDevelopment(scope, reviewed) && both.calls.length === 0 && !cost.amount &&
  cost.label.includes("主工作台") && cost.label.includes("外部费用未知") &&
  !cost.label.includes("未授权本机模型调用"), "独审端用量与主工作台调用分账，外部费用未知");
console.log("PASS reviewer identities, independent budget, signed usage by round, missing and invalid records");

const interruption: Change = { ...configured, phase: "trial", summary: "独审结果未知", unresolvedReview:{attempt:1} };
const interrupted = { ...view, development:interruption, statusLabel:"独审结果未知" };
const unknown = records(interruption);
check(matchesDevelopment(scope, interrupted) &&
  ["独审结果未知","原独审方已确认审阅中断","未取得原始答复","结论与实际用量未知","不会自动重发或交付","原单保留，可复核"]
    .every(part => unknown.includes(part)), "签署的中断声明与当前版一致");
check(!/等待|通过|调用|付费上限为零|个词元/.test(unknown) && !readCost(interrupted).amount,
  "未知的答复不等于没有消耗，也不能继续显示等待或通过");
const projection = adaptFactsToV9(facts, interrupted);
check(!projection.deliverables.length && projection.tasks[0].summary === "独审结果未知",
  "未形成结论，任务仅显示原单状态");
check([configured, held, metered, both].every(row => !records(row).includes("独审结果未知")),
  "区分接件、证据不足、超长答复和已有结论");

const later: Change = { ...interruption, attempt:2, unresolvedReview:{attempt:2},
  roundReviews:[firstReview], reviewUsage:[usage] };
const prior = records(later);
check(matchesDevelopment(scope, {...view, development:later}) &&
  prior.includes("第 1 版独审调用 3 次，共 125 个词元") && prior.includes("第 2 版独审结果未知") &&
  !prior.includes("第 2 版独审调用"), "上一版回执仅归入上一版");
for (const [phase, status, paused, summary] of [
  ["trial", "running", false, "独审结果未知"],
  ["paused", "paused", true, "已暂停派工。"],
  ["blocked", "blocked", false, "任务已停止派工。"],
  ["blocked", "blocked", true, "任务已停止派工。"],
] as const) {
  const development = {...later, phase, summary};
  const current = {...view, status, paused, development};
  check(matchesDevelopment(scope, current) && adaptFactsToV9(facts, current).tasks[0].summary === summary &&
    records(development) === prior, "以当前状态为准，保留上轮回执和本轮中断事实");
  for (const other of ["running", "paused", "blocked", "awaiting_review", "completed"]) {
    if (other !== status) check(!matchesDevelopment(scope, {...current, status:other}), "中断后状态与阶段不得错配");
  }
  if (phase !== "blocked") check(!matchesDevelopment(scope, {...current, paused:!paused}), "暂停标记必须一致");
  check(!matchesDevelopment(scope, {...current, development:{...development, review:"已通过"}}),
    "暂停和停止也不能混入新结论");
}
for (const patch of [{unresolvedReview:{attempt:1}}, {unresolvedReview:{attempt:2, calls:0}},
  {reviewEngine:undefined}, {reviewUsage:[{...usage, total:126}]}, {roundReviews:[]},
  {reviewUsage:[{...usage, calls:0, prompt:0, completion:0, total:0}]},
  {phase:"revision"}, {reviewUsage:[usage, second]}, {reviewUsage:[second]}, {review:"已通过"}, {roundReviews:both.roundReviews},
  {insufficientReview:{attempt:2,contextReview:true}}, {nonconformingReview:{attempt:2}}]) {
  const inconsistent = {...later, ...patch};
  check(!matchesDevelopment(scope, {...view, development:inconsistent}) &&
    !records(inconsistent).includes("个词元"), "拒绝跨轮次或冲突的中断记录");
}
check(!matchesDevelopment(scope, {...interrupted, status:"awaiting_review"}) &&
  !matchesDevelopment(scope, {...verified, development:{...interruption, phase:"delivery"}}) &&
  !matchesDevelopment(old, {...view, development:{...modelChange, calls:[call], unresolvedReview:{attempt:1}}}),
  "中断声明不能混入已交付版本或非委托项目");
console.log("PASS 独审中断不推断结论或用量，保留可核对的上轮回执");
