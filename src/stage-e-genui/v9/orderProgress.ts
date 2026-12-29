import type { OrderProgress, WorkbenchView } from "../workbenchFacts.ts";

const reports = { inventory:"校验清单", duplicates:"查重报告", handover:"交接清单和查重报告", costs:"成本报告" };

/** Use the host's evidence projection only. No clock or model estimates. */
export function deliveryStages(view: WorkbenchView) {
  const s = view.projectDelivery;
  const p = s?.progress;
  if (!p || !s || s.ownerReturn?.status === "returned" || s.attention || s.checkFailed || s.releaseChanged || view.paused ||
      !Array.isArray(p.steps) || p.steps.length !== 5 || p.steps.some(t => typeof t !== "string" || !t.trim()) ||
      new Set(p.steps).size !== p.steps.length || !Number.isInteger(p.done) || p.done < 1 || p.done > p.steps.length ||
      !["running", "awaiting_review", "completed"].includes(view.status) ||
      (p.done === p.steps.length) !== s.verified || (p.done >= 4) !== (view.status === "completed")) return;
  const label = "交付进度 " + Math.floor(p.done * 100 / p.steps.length) + "%";
  return { ...p, label };
}

export function summaryName(work?: OrderProgress) {
  return work && reports[work.kind] || "汇总结果";
}

function phase(work: OrderProgress) {
  if (work.unsettled) return "仍有执行或结算记录待核对";
  if (work.summaryReady) {
    if (work.pendingSummary) return summaryName(work) + "已生成，等待独审";
    if (work.pendingInputs) return "汇总后还需复核 " + work.pendingInputs + " 份材料";
    return summaryName(work) + "已生成";
  }
  const count = work.checked === work.inputCount ? String(work.checked) : work.checked + "/" + work.inputCount;
  return count + " 份材料已校验，" + (work.kind === "costs" ? "尚未汇总成本" :
    work.kind === "duplicates" ? "尚未汇总重复项" : "尚未生成" + summaryName(work));
}

/** A short line for the active task only. Matching text or having a seat never implies a review. */
export function progressLine(view: WorkbenchView) {
  const s = view.projectDelivery;
  if (!s) return view.statusLabel;
  if (s.releaseChanged) return `应用文件已变化，处理暂停。请重新解压原包，用原${s.rehearsal ? "演练" : "项目"}目录重启。`;
  if (s.checkFailed) return "交付核验未通过，请打开任务查看。";
  if (s.ownerReturn?.status === "returned") return s.ownerReturn.nextGoal
    ? "本人已退回本版，修改工单已登记" : "本人已退回本版，未安排修改";
  if (s.accepted) return s.pending ? "签收已记录，经验尚未全部保存" : "签收已记录";
  if (s.verified && view.development?.commissioned) return "已交付，可下载对照，等待你本人签收。";
  if (s.verified) return "独审与核验已通过，可以查看交付";
  if (view.development) return view.development.summary;
  if (view.paused || view.status === "paused_by_authority") return view.statusLabel;
  if (s.attention) return "处理暂停，请查看任务详情";
  if (view.status === "awaiting_review") {
    const step = s.work ? phase(s.work) + "。" : "";
    if (s.trialNoSigner) return step + "演练未连接独审员，停在待审。";
    if (s.work?.unsettled) return step;
    if (s.work?.summaryReady) return phase(s.work) + (s.automatic ? "，通过后自动继续。" : "。");
    return step + (s.automatic ? "已送独审，通过后自动继续" : "等待独立审核");
  }
  if (view.status === "completed") return s.automatic ? "正在核对交付" : "请核验交付";
  if (view.status === "running" && s.automatic && s.work && !s.work.unsettled) {
    return "已接单。保持本机服务运行，关掉页面也会继续办理。";
  }
  return view.statusLabel;
}

export function pendingExplanation(view: WorkbenchView) {
  const s = view.projectDelivery;
  if (!s || view.status !== "awaiting_review" || s.releaseChanged || view.paused) return "";
  if (s.attention || s.work?.unsettled) return "请先检查审查材料、执行结算和授权。";
  if (s.trialNoSigner) {
    return "本次演练没有独立签署人，不能交付。审查材料已保留。要完成独审，请新开演练并指定独立审查员。任命常设席位不会授予本单签署权。";
  }
  return s.automatic ? "保持本机服务运行。审查通过后会自动继续，关掉页面也可以。" :
    "独立审查员签署后，检查进度即可继续。";
}

export function workLines(work: OrderProgress, waiting: boolean) {
  const lines = ["已核对材料　" + work.checked + "/" + work.inputCount + " 份"];
  if (work.unsettled) return [...lines, "仍有执行或结算记录待核对"];
  if (work.summaryReady) {
    lines.push("已生成" + summaryName(work));
  } else if (waiting) {
    lines.push("通过材料独审后，才能生成" + summaryName(work));
  }
  if (waiting && work.pendingInputs) lines.push((work.summaryReady ? "汇总后待复核" : "待独审材料") + "　" + work.pendingInputs + " 份");
  if (waiting && work.pendingSummary) lines.push("汇总结果待独审");
  return lines;
}
