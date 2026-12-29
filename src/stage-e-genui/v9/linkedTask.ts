import type { MuseV9Model } from "./shellModel";
import type { V9Task } from "./types";

// list_goals projects the first 80 code points of the original request.
// A full-length title may be truncated, so even an equal prefix is insufficient.
function exact(tasks: V9Task[], brief: string) {
  const matches = tasks.filter(task => task.title === brief);
  if (matches.length !== 1) return;
  const {id, remoteId} = matches[0];
  if (typeof remoteId !== "string" || !/^g-[a-f0-9]{10}$/.test(remoteId) ||
      id !== "live-ws-" + remoteId || tasks.some(task => task !== matches[0] &&
        (task.id === id || task.remoteId === remoteId))) return;
  return remoteId;
}

export function localOffer(m: MuseV9Model) {
  const available = (name?: string) => Boolean(name && (!m.remainingObjectives || m.remainingObjectives.includes(name)));
  const used = Boolean(m.approved && !m.development && m.remainingObjectives?.length === 0);
  const scope = used ? m.costScope ? "这批报价已安排比较，可回到任务查看。" : "这批文件已安排核对，可回到任务查看。"
    : m.reviewQuestions ? "可以直接问这批文件里有没有内容相同的。本轮只查重，不会删除或发送原件。"
    : m.reviewObjective ? "本轮独审只受理「" + m.reviewObjective + "」。请用这句原话交办。"
    : m.costScope ? "能按预算比较这批报价的总成本。"
    : "能办理" + [
        available(m.duplicateObjective) && "查找重复文件",
        available(m.approved) && (m.approved === "生成项目文件校验清单" ? "生成校验清单" : m.approved),
        available(m.handoverObjective) && "交接核对",
      ].filter(Boolean).join("、") + "。不会修改原件。";
  return {available, used, scope};
}

export function claimedGoal(m: MuseV9Model, brief: string): string | false {
  if (!m.adapted.isLiveBackend || !m.onIntent || m.development || !m.approved ||
      !Number.isSafeInteger(m.inventorySize) || (m.inventorySize ?? 0) <= 0 ||
      !Array.isArray(m.remainingObjectives) || m.remainingObjectives.includes(brief) ||
      typeof brief !== "string" || !brief || brief !== brief.trim() || [...brief].length >= 80) return false;

  // A combined order can retire other offers too. Their absence from the
  // remaining list alone does not identify the order the user actually made.
  const offers = [m.approved, m.handoverObjective, m.duplicateObjective];
  if (offers.filter(name => name === brief).length !== 1) return false;
  const goal = exact(m.adapted.tasks, brief);
  if (!goal || exact(m.tasks, brief) !== goal) return false;
  if (m.view?.id === goal) {
    const expected = brief === m.handoverObjective ? "handover" : brief === m.duplicateObjective
      ? "duplicates" : m.costScope ? "costs" : "inventory";
    const work = m.view.projectDelivery?.work;
    if (m.view.development || m.view.shape === "development" || m.view.text !== brief ||
        (work && work.kind !== expected)) return false;
  }

  return goal;
}

export function openClaimedTask(m: MuseV9Model, brief: string): boolean {
  const goal = claimedGoal(m, brief);
  if (!goal) return false;
  m.setSpace("tasks");
  m.setSheetTarget({kind: "task", id: "live-ws-" + goal});
  m.setMode("sheet");
  void m.openGoal(goal);
  return true;
}
