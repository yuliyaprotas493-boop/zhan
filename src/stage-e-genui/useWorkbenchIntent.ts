// All commands use the selected scope, current view and existing session.
// Never grant a goal from a discussion or a predicted preference.
import { useCallback, useRef, useState, type RefObject } from "react";
import type { ConnectionState } from "./facts";
import type { WorkbenchFacts, WorkbenchView } from "./workbenchFacts";
import type { useLocalState } from "./renderer";
import type { V9IntentResult } from "./v9";
import type { PendingGoals } from "./pendingGoals";
import type { CostScope } from "./costs";
import { stageERequest as req, type StageERes as Res } from "./stageEClient";
import { matchesDevelopment, type DevelopmentScope } from "./development";
import { downloadChange } from "./changeDownload";
import { canCompare, comparisonResult, followupRequest, followupResult, reuseConfirmed, reuseRequest } from "./v9/learning";
import { returnAvailable, validReturnReason } from "./v9/ownerReturn";

type Inputs = {
  facts: WorkbenchFacts;
  view: WorkbenchView | null;
  local: ReturnType<typeof useLocalState>[0];
  setLocal: ReturnType<typeof useLocalState>[1];
  refresh: (id?: string | null) => Promise<V9IntentResult>;
  token: RefObject<string>;
  reading: RefObject<number>;
  refreshTarget: RefObject<string | null>;
  goalRef: RefObject<string | null>;
  connection: ConnectionState;
  pendingGoals: PendingGoals;
  development?: DevelopmentScope;
  personalSpace: boolean;
  approved: string;
  duplicateObjective: string;
  handoverObjective: string;
  budget?: CostScope;
  remainingObjectives?: string[];
};

export function useWorkbenchIntent({
  facts, view, local, setLocal, refresh, token, reading, refreshTarget, goalRef, connection,
  pendingGoals, development, personalSpace, approved, duplicateObjective, handoverObjective, budget, remainingObjectives,
}: Inputs) {
  const [outcome, setOutcome] = useState<{ state: string; message: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [verifyText, setVerifyText] = useState("");
  const version = useRef<string | undefined>(undefined);
  version.current = connection === "connected" && view?.projectDelivery?.verified ? view.capsuleIntegrity : undefined;
  const learningRevision = useRef<string | undefined>(undefined);
  learningRevision.current = view?.projectDelivery?.learning?.revision;
  const returning = useRef(false);

  const onIntent = useCallback(async (actionId: string, submitted?: string): Promise<V9IntentResult> => {
    if (personalSpace && actionId !== "workspace.refresh")
      return { status: "failed", message: "这里仅记录和讨论，尚未授权执行。" };
    // 在新详情到达前，上一单只供显示。切换、返回和刷新仍可抢占此次读取。
    const matchesTarget = () => (view?.id ?? null) === refreshTarget.current && goalRef.current === refreshTarget.current;
    if (!matchesTarget() && !actionId.startsWith("goal.open:") &&
        !["goal.close", "workspace.refresh", "goal.submit"].includes(actionId))
      return { status: "failed", message: "任务已切换，请重新打开详情。" };
    if (actionId === "project.return.revise" || actionId === "project.return.close") {
      const remaining = returnAvailable(view);
      const revise = actionId === "project.return.revise";
      const capsule = view?.capsuleIntegrity;
      if (!view || !capsule || capsule !== version.current || remaining === null || (revise && !remaining) ||
          returning.current || !validReturnReason(submitted))
        return { status: "failed", message: "请核对当前版本、退回说明和剩余工单数。" };
      const credential = token.current;
      const unknown = { status: "unknown" as const, message: "退回结果尚未确认，请重新打开原单核对。" };
      returning.current = true;
      try {
        const r = await req("/api/stage-e/workspaces/" + encodeURIComponent(view.id) + "/return", credential,
          { capsuleSha256: capsule, reason: submitted, action: revise ? "revise" : "close" });
        // A notification for this same version can arrive before the HTTP reply. A different
        // selection or session must never be reclaimed by the original click.
        if (!matchesTarget() || version.current !== capsule || credential !== token.current ||
            (await refresh(view.id)).status !== "confirmed" || !matchesTarget() || credential !== token.current)
          return unknown;
        if (r.status === 403) return { status: "failed", message: "当前授权无法退回本版。" };
        if (development?.commissioned && development.localText && r.status === 409 &&
            r.body?.textScope === true && r.body.error) return {status:"failed", message:r.body.error + " 未安排修改。"};
        if (r.status === 409 || r.status === 400) return { status: "failed", message: r.body?.orderLimitReached
          ? "工单额度已用完，未安排修改。可以仅退回本版。" : "未能退回，请核对当前状态和版本。" };
        const result = r.body as WorkbenchView | null;
        const choice = result?.projectDelivery?.ownerReturn;
        if (r.status !== 200 || result?.id !== view.id || result.capsuleIntegrity !== capsule ||
            !matchesDevelopment(development, result) || choice?.status !== "returned" ||
            choice.reason !== submitted || !!choice.nextGoal !== revise) return unknown;
        return { status: "confirmed", message: revise ? "本版已退回，修改工单已登记。" : "本版已退回。" };
      } finally { returning.current = false; }
    }
    if (actionId === "project.learning-check" || actionId === "project.learning-followup") {
      const credential=token.current;
      const missing={status:"failed" as const,message:"本次经验没能核对。请检查签收记录和工程授权后重试。"};
      if (!view || !canCompare(view) || !development?.commissioned || !development.localText ||
          !matchesDevelopment(development,view)) return missing;
      const future=actionId==="project.learning-followup";
      const payload=future?followupRequest(view):{capsuleSha256:view.capsuleIntegrity};
      const current=()=>matchesTarget() && token.current===credential && view.capsuleIntegrity===version.current &&
        (future ? !!submitted && submitted===learningRevision.current && submitted===view.projectDelivery?.learning?.revision :
          submitted===view.capsuleIntegrity);
      if (!payload || !current()) return missing;
      const path="/api/stage-e/workspaces/"+encodeURIComponent(view.id)+(future?"/learning-followup":"/learning-check");
      const response=await req(path,credential,payload,120000);
      if (!current() || response.status!==200) return missing;
      const message=(future?followupResult:comparisonResult)(view,response.body);
      return message ? {status:"confirmed",message} : missing;
    }
    if (actionId.startsWith("project.learning.")) {
      const payload = view && reuseRequest(view, actionId, submitted);
      const request = reading.current;
      const credential = token.current;
      const current = () => submitted === learningRevision.current && matchesTarget() &&
        payload?.capsuleSha256 === version.current && credential === token.current && request === reading.current;
      if (!payload || !current()) return { status: "failed", message: "任务或授权已变化，请重新打开详情。" };
      const r = await req("/api/stage-e/workspaces/" + encodeURIComponent(view.id) + "/learning", credential, payload);
      // An intervening navigation or SSE refresh owns the next view. Never reopen the old task.
      const unknown = { status: "unknown" as const, message: "复用设置尚未确认，请重新查看任务。" };
      if (!current() || (await refresh(view.id)).status !== "confirmed") return unknown;
      if (r.status === null || (r.status === 200 && !reuseConfirmed(r.body as WorkbenchView | null, view.id, payload))) return unknown;
      if (r.status !== 200) return { status: "failed", message: r.status === 403
        ? "无权更改复用设置。" : "未能更改复用设置，请核对当前状态。" };
      return { status: "confirmed", message: "复用设置已更新。" };
    }
    if (actionId === "project.archive" || actionId === "project.proof" || actionId === "project.trial-copy") {
      const trial = view?.deliverable?.change?.trial;
      const credential = token.current;
      const current = () => matchesTarget() && submitted === version.current && credential === token.current;
      if (!view || !submitted || !trial || !current())
        return { status: "failed", message: "当前交付已变化，请重新打开。" };
      const kind = actionId === "project.trial-copy" ? "trial-copy" : actionId === "project.proof" ? "proof" : "archive";
      if (kind === "trial-copy" && !view.development?.trialSourceCount)
        return { status: "failed", message: "本版没有可核对的完整源码清单。" };
      const result = await downloadChange(view.id, submitted, trial, credential, current, kind);
      if (result.status === "failed" && current()) void refresh(view.id);
      return result;
    }
    if (["project.advance", "project.verify", "project.accept"].includes(actionId)) {
      if (!view?.projectDelivery || view.id !== goalRef.current || submitted !== view.capsuleIntegrity)
        return { status: "failed", message: "任务版本已变化，请重新打开详情。" };
      const op = actionId.slice(8);
      if (op === "accept" && (returning.current || view.projectDelivery.ownerReturn?.status === "returned"))
        return { status: "failed", message: "本版已有退回决定，请核对当前状态。" };
      setBusy(actionId);
      try {
        const r = await req("/api/stage-e/workspaces/" + encodeURIComponent(view.id) + "/" + op,
          token.current, op === "accept" ? { capsuleSha256: submitted } : {});
        if (!matchesTarget()) return { status: "unknown", message: "任务已切换，请重新打开核对结果。" };
        const updated = await refresh(view.id);
        if (updated.status !== "confirmed") return updated;
        if (r.status !== 200) return { status: "failed", message: r.status === 403 ? "授权已失效。" : "结果尚未确认，请重新核对交付。" };
        if (op === "verify" && r.body?.verdict !== "PASS") return { status: "failed", message: "核验未通过，暂不能签收。" };
        return { status: "confirmed", message: op === "advance" && r.body?.status === "awaiting_review" ? "还有内容等待独审。" : "已更新交付状态。" };
      } finally { setBusy(null); }
    }
    const targeted = /^(goal\.(?:pause|resume|replan)|decision\.(?:approve|reject|answer)):/.exec(actionId);
    const a = facts.actions.find((x) => x.id === actionId)
      ?? (actionId.startsWith("goal.open:") ? { id: actionId, enabled: true, kind: "read" as const, label: "打开", effect: "查看这个目标的工作现场。" } : undefined)
      ?? (actionId === "goal.submit" ? { id: actionId, enabled: true, kind: "goal-intent" as const, label: "交给工作台", effect: "提交目标。" } : undefined)
      ?? (targeted ? { id: actionId, enabled: true, kind: "owner-command" as const, label: "操作", effect: "向后端提交这项操作。" } : undefined);
    if (!a) { setOutcome({ state: "refused", message: "当前工作状态没有这个可执行动作。" }); return { status: "failed", message: "当前工作状态没有这个可执行动作。" }; }
    if (!a.enabled) { setOutcome({ state: "refused", message: a.reason ?? "当前不可用" }); return { status: "failed", message: a.reason ?? "当前不可用" }; }
    if (a.confirm && !window.confirm(a.confirm)) { setOutcome({ state: "refused", message: "你取消了，未执行。" }); return { status: "failed", message: "你取消了，未执行。" }; }
    if (a.kind === "local") { void refresh(null); return { status: "confirmed", message: "已返回。" }; }
    if (actionId === "workspace.verify" && goalRef.current) {
      const r = await req("/api/stage-e/workspaces/" + goalRef.current + "/verify", token.current, {});
      if (!matchesTarget()) return { status: "unknown", message: "任务已切换，请重新打开核对结果。" };
      const b = (r.body ?? {}) as Record<string, unknown>;
      setVerifyText(JSON.stringify({ task_passed: b.task_passed, integrity_passed: b.integrity_passed, overall: b.overall,
        taskVerdict: b.taskVerdict, integrityVerdict: b.integrityVerdict, verdict: b.verdict, failing: b.failing, workbench: b.workbench }, null, 1));
      return r.status === 200 ? { status: "confirmed", message: "核验已返回。" } : r.status === null ? { status: "unknown", message: "核验时连接中断。" } : { status: "failed", message: "核验没跑通。" };
    }
    if (a.kind === "read") {
      if (actionId.startsWith("goal.open:")) {
        const id = actionId.slice(10);
        return refresh(id);
      }
      return refresh();
    }
    const body = (a.request ?? {}) as Record<string, unknown>;
    setBusy(actionId);
    try {
      let r: Res;
      if (actionId === "goal.submit") {
        const original = String(submitted ?? local["draft.goal"] ?? "");
        const text = development?.commissioned && development.localText ? original : original.trim();
        if (!text) { setOutcome({ state: "refused", message: "先写下目标再提交。" }); return { status: "failed", message: "先写下目标再提交。" }; }
        let confirmation: string | undefined;
        if (!development && approved && text !== approved) {
          const preview = await req("/api/stage-e/intent-preview", token.current, { text });
          const plan = preview.body;
          if (preview.status !== 200 || !plan || typeof plan.objective !== "string" || ![approved, duplicateObjective, handoverObjective].filter(Boolean).includes(plan.objective) || typeof plan.confirmation !== "string"
              || typeof plan.files !== "number") {
            return { status: "failed", canDiscuss: preview.status === 403 && plan?.canDiscuss === true, message: preview.status === 403
              ? "无法确认全部要求都在授权范围内，未施工。请修改原文。" : "暂时无法核对授权计划，未施工。" };
          }
          if (remainingObjectives && !remainingObjectives.includes(plan.objective))
            return {status: "failed", message: "这项工作已安排，或已包含在另一项任务中。原话还在这里，可到任务查看。"};
          if (plan.autoStart !== true && !window.confirm(`你的目标是「${text}」。\n将只读核验已授权的 ${plan.files} 个文件，${budget ? "比较不同使用期限的总成本" : plan.objective === handoverObjective ? "列出重复文件、生成校验清单" : plan.objective === duplicateObjective ? "按内容分组列出重复文件" : "生成 SHA-256 清单"}并交独审。不会改动源文件。\n确认开始？`))
            return { status: "failed", message: "已取消，原文已保留。" };
          confirmation = plan.confirmation;
        }
        const { requestId, release } = await pendingGoals.claim(text);
        r = await req("/api/stage-e/goals", token.current, { text, requestId, confirmation });
        if (r.status === 200 && typeof r.body?.id === "string" && r.body.id) {
          release();
          setLocal("draft.goal", "");
        } else if (development?.commissioned && development.localText && r.status === 409 &&
            r.body?.textScope === true && r.body.error) {
          release();
          return { status: "failed", message: r.body.error + " 原话已保留，未占用工单。" };
        } else if (development?.commissioned && r.status === 409 && r.body?.orderLimitReached === true) {
          release();
          return { status: "failed", message: "本项目已授权的工单已用完。原话已保留，可回到任务查看原单。" };
        } else if (r.status === null || r.status === 200 || r.status === 408 || r.status === 409 || r.status >= 500) {
          const message = "提交结果尚未确认，可用原文重试。";
          setOutcome({ state: "unknown", message });
          return { status: "unknown", message };
        } else {
          release();
          if (r.status === 403 && development?.commissioned) {
            await refresh();
            return { status: "failed", message: "未能确认派工授权，请核对本项目授权和成员任期。" };
          }
          if (r.status === 403 && r.body?.error === "order already claimed") {
            await refresh();
            return { status: "failed", message: "这批文件已经安排过了。请回到任务看进度，不会重复派工。" };
          }
          if (r.status === 403) return { status: "failed", message: "目标未获授权，请按已授权的原文提交。" };
        }
      } else if (body.op === "reconcile") {
        const evidence = String(local["reconcile.evidence:" + String(body.unitId)] ?? "").trim();
        if (!evidence) { setOutcome({ state: "refused", message: "请先写明核对依据再提交。" }); return { status: "failed", message: "请先写明核对依据再提交。" }; }
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/reconcile", token.current, { unitId: body.unitId, outcome: body.outcome, evidence });
      } else if (targeted && actionId.startsWith("goal.") && !facts.actions.some((x) => x.id === actionId)) {
        const [verb, goal] = actionId.split(":");
        const action = verb.slice("goal.".length);
        r = await req("/api/stage-e/workspaces/" + encodeURIComponent(goal) + "/action", token.current, { action });
      } else if (targeted && actionId.startsWith("decision.") && !facts.actions.some((x) => x.id === actionId)) {
        const [verb, decisionId] = actionId.split(":");
        const action = verb.slice("decision.".length);
        const payload: Record<string, unknown> = { action, decisionId };
        if (action === "answer") {
          const ans = String(submitted ?? "").trim();
          if (!ans) { setOutcome({ state: "refused", message: "先填写回复再提交。" }); return { status: "failed", message: "先填写回复再提交。" }; }
          payload.text = ans;
        }
        if (!goalRef.current) return { status: "failed", message: "还没有打开现场。" };
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/action", token.current, payload);
      } else if (body.op === "handoff") {
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/handoff", token.current, {});
      } else {
        const payload: Record<string, unknown> = { action: body.action, decisionId: body.decisionId };
        if (body.action === "answer") {
          const ans = String(submitted ?? local["answer:" + body.decisionId] ?? "").trim();
          if (!ans) { setOutcome({ state: "refused", message: "先填写回复再提交。" }); return { status: "failed", message: "先填写回复再提交。" }; }
          payload.text = ans;
        }
        r = await req("/api/stage-e/workspaces/" + goalRef.current + "/action", token.current, payload);
      }
      if (r.status === 200) setOutcome({ state: "confirmed", message: "「" + a.label + "」已由服务端确认。" + (body.op === "handoff" && r.body?.continuity?.lastHandoffLabel ? r.body.continuity.lastHandoffLabel : "") });
      else if (r.status === null) setOutcome({ state: "unknown", message: "「" + a.label + "」结果未知：连接中断。请刷新核对。" });
      else setOutcome({ state: "refused", message: "「" + a.label + "」没有执行：" + (r.body?.error ?? r.status) });
      if (actionId === "goal.submit" || matchesTarget()) await refresh(r.body?.id ?? goalRef.current);
      if (r.status === 200) return { status: "confirmed", message: "服务端已确认。" };
      if (r.status === null) return { status: "unknown", message: "连接中断，服务端是否收到未知。" };
      return { status: "failed", message: String(r.body?.error ?? r.status) };
    } finally { setBusy(null); }
  }, [facts, local, refresh, setLocal, pendingGoals, view, development, approved, duplicateObjective, handoverObjective, budget, remainingObjectives, personalSpace]);

  return { onIntent, busy, outcome, verifyText, setVerifyText };
}
