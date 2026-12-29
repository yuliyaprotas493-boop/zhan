/** Synthetic states exercise wording only, never to assert a submitted or signed order. */
import type { OrderProgress, WorkbenchView } from "./workbenchFacts.ts";
import { deliveryStages, pendingExplanation, progressLine, summaryName, workLines } from "./v9/orderProgress.ts";

function check(ok: boolean) {
  if (!ok) throw new Error("inaccurate project status");
}

const work:OrderProgress = {kind:"costs", inputCount:4,checked:4,pendingInputs:4,
  pendingSummary:false,summaryReady:false,unsettled:false};
const get = (fields:Partial<NonNullable<WorkbenchView["projectDelivery"]>>,status="awaiting_review") => ({
  status, statusLabel:"处理中", projectDelivery:{work, rehearsal:true, automatic:true,verified:false,accepted:false,...fields},
}) as WorkbenchView;
for (const [kind, summary] of Object.entries({inventory:"校验清单", duplicates:"查重报告",
    handover:"交接清单和查重报告", costs:"成本报告"})) {
  const w = {...work,kind:kind as OrderProgress["kind"]};
  check(summaryName(w) === summary);
  const row = get({work:w,trialNoSigner:true});
  check(progressLine(row).includes("4 份材料已校验") && progressLine(row).includes("停在待审"));
  check(pendingExplanation(row).includes("没有独立签署人") && !pendingExplanation(row).includes("可自动"));
  check(workLines(w,true).some(t=>t.includes("才能生成"+summary)));
  check(!workLines(w,false).some(t=>t.includes("待独审")));
}
const review = {...work,summaryReady:true,pendingInputs:0,pendingSummary:true};
check(progressLine(get({work:review})).startsWith("成本报告已生成，等待独审"));
check(progressLine(get({work:{...work,summaryReady:true}})).startsWith("汇总后还需复核 4 份材料"));
check(!progressLine(get({work:review})).includes("已送独审"));
check(progressLine(get({work:undefined,trialNoSigner:true})) === "演练未连接独审员，停在待审。");
check(progressLine(get({work:{...work,unsettled:true}})).includes("结算记录待核对"));
check(!progressLine(get({attention:true})).includes("自动继续"));
check(!pendingExplanation(get({releaseChanged:true})));
check(progressLine(get({verified:true,accepted:true,pending:true},"completed")).includes("尚未全部保存"));
check(progressLine(get({checkFailed:true},"completed")).includes("核验未通过"));
check(progressLine(get({verified:true},"completed")).includes("可以查看交付"));
check(progressLine(get({},"completed")) === "正在核对交付");
check(progressLine(get({},"running")).includes("关掉页面"));
const steps = ["接收","校验","汇总","独审","交付"];
const measured = (done: number) => ({ done, steps });
check(deliveryStages(get({ progress:measured(2), trialNoSigner:true }))?.label === "交付进度 40%");
check(deliveryStages(get({ progress:measured(5), verified:true }, "completed"))?.label === "交付进度 100%");
for (const row of [get({}), get({ progress:measured(5) }, "completed"),
  get({ progress:measured(4) }), get({ progress:measured(2.5) }),
  get({ progress:measured(2) }, "blocked"), get({ progress:measured(2), releaseChanged:true }),
  get({ progress:{done:1,steps:[]}}), get({ progress:measured(3), attention:true }),
  get({ progress:measured(4), checkFailed:true }, "completed")]) check(deliveryStages(row) === undefined);
console.log("PASS host-projected checkpoints, incomplete, failed, invalid, unknown, stale and verified states");
console.log("PASS four report types, no signer, summary, recheck, unverified, acceptance and fallback states");
