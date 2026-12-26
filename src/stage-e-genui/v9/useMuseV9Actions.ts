import { useCallback } from "react";
import type { Dispatch, SetStateAction } from "react";
import { parseQuickInput } from "./storage";
import type { V9Decision, V9Space, V9Mode, V9Task } from "./types";
import type { MuseV9ShellProps } from "./shellProps";

export function useMuseV9Actions(args: {
  onIntent: MuseV9ShellProps["onIntent"];
  adaptedLive: boolean;
  quickText: string;
  setQuickText: Dispatch<SetStateAction<string>>;
  setMode: Dispatch<SetStateAction<V9Mode>>;
  setSpace: Dispatch<SetStateAction<V9Space>>;
  setDecisions: Dispatch<SetStateAction<V9Decision[]>>;
  setTasks: Dispatch<SetStateAction<V9Task[]>>;
  showToast: (text: string, undo?: () => void) => void;
}) {
  const { onIntent, adaptedLive, quickText, setQuickText, setMode, setSpace, setDecisions, showToast } = args;
  // Decision mutations
  const toggleClause = useCallback((decId: string, clauseId: string) => {
    setDecisions((prev) =>
      prev.map((d) =>
        d.id !== decId
          ? d
          : { ...d, clauses: d.clauses.map((c) => (c.id === clauseId ? { ...c, keep: !c.keep } : c)) },
      ),
    );
  }, []);

  const commitDecision = useCallback(
    async (dec: V9Decision, reply?: string) => {
      if (!dec.remoteId || !onIntent) {
        showToast("还没有可提交的决定。");
        return;
      }
      let actionId = `decision.approve:${dec.remoteId}`;
      let text: string | undefined;
      if (dec.kind === "question") {
        if (dec.selected === "B") {
          setDecisions((prev) => prev.map((d) => (d.id === dec.id ? { ...d, held: true } : d)));
          showToast("已先放着");
          return;
        }
        const ans = (reply ?? "").trim();
        if (!ans) {
          showToast("请先写下回复。");
          return;
        }
        actionId = `decision.answer:${dec.remoteId}`;
        text = ans;
      } else if (dec.selected === "B") {
        actionId = `decision.reject:${dec.remoteId}`;
      }
      const result = await onIntent(actionId, text);
      if (result && result.status === "confirmed") {
        setDecisions((prev) =>
          prev.map((d) => (d.id === dec.id ? { ...d, committed: dec.selected, held: false } : d)),
        );
        showToast(dec.kind === "question" ? "回复已提交" : dec.selected === "B" ? "已拒绝" : "已同意");
        return;
      }
      showToast((result && "message" in result ? result.message : "") || "没有得到后端确认。");
    },
    [onIntent, showToast],
  );

  const openGoal = useCallback(
    async (goalId: string) => {
      if (!onIntent) return;
      const result = await onIntent(`goal.open:${goalId}`);
      if (result && result.status !== "confirmed") showToast(result.message || "这个任务没有打开。");
    },
    [onIntent, showToast],
  );

  const runTaskAction = useCallback(
    async (goalId: string, action: "pause" | "resume" | "replan") => {
      if (!onIntent) return;
      const result = await onIntent(`goal.${action}:${goalId}`);
      if (result && result.status === "confirmed") {
        showToast(action === "pause" ? "已暂停" : action === "resume" ? "已恢复" : "已重新规划");
        return;
      }
      showToast((result && "message" in result ? result.message : "") || "这项操作没有完成。");
    },
    [onIntent, showToast],
  );

  const holdDecision = useCallback(
    (dec: V9Decision) => {
      const prevCommitted = dec.committed;
      const prevHeld = Boolean(dec.held);
      setDecisions((prev) =>
        prev.map((d) => (d.id === dec.id ? { ...d, committed: null, held: true } : d)),
      );
      showToast("已搁置", () => {
        setDecisions((prev) =>
          prev.map((d) => (d.id === dec.id ? { ...d, committed: prevCommitted, held: prevHeld } : d)),
        );
        showToast("已撤回");
      });
    },
    [showToast],
  );

  // Quick input submit (Postel's Law parseQuickInput)
  const submitQuickInput = useCallback(() => {
    const parsed = parseQuickInput(quickText);
    if (!parsed.title) return;
    if (!adaptedLive) {
      showToast("请先在右下角菜单连接后端");
      return;
    }
    if (!onIntent) {
      showToast("现在不能提交。");
      return;
    }
    const title = parsed.title;
    setQuickText("");
    setMode("idle");
    void Promise.resolve(onIntent("goal.submit", title)).then((result) => {
      if (result && result.status === "confirmed") {
        setSpace("tasks");
        showToast("已交给工作台");
        return;
      }
      if (result && result.status === "unknown") setQuickText((draft) => draft || quickText);
      showToast((result && "message" in result ? result.message : "") || "没有提交成功。");
    });
  }, [adaptedLive, onIntent, quickText, showToast]);


  return { toggleClause, commitDecision, holdDecision, submitQuickInput, openGoal, runTaskAction };
}
