import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { commissionedCost, textCost } from "../development";
import type { PersonalIntake, PersonalPreview, PersonalTopic } from "../personalIntake";
import { issueSelection, readSelection, type Selection } from "./personalSelection.ts";
import type { MuseV9Model } from "./shellModel";

type Page = Selection
  | { kind: "pending"; message: string }
  | { kind: "list"; topics: PersonalTopic[] };

export function PersonalIntakeSheet({ m, client }: { m: MuseV9Model; client: PersonalIntake }) {
  const [page, setPage] = useState<Page>({ kind: "pending", message: "正在读取标题…" });
  const panel = useRef<HTMLElement>(null);
  const busy = useRef(false);
  // The picker unmounts on exit or grant change. Never navigate from a late reply.
  const run = async (message: string, action: () => Promise<Page>, failure: Page) => {
    if (!panel.current || busy.current) return;
    busy.current = true;
    setPage({ kind: "pending", message });
    try {
      const next = await action();
      if (panel.current) setPage(next);
    } catch {
      if (panel.current) setPage(failure);
    } finally {
      busy.current = false;
    }
  };
  const list = () => run("正在读取标题…", async (): Promise<Page> => ({
    kind: "list", topics: await client.list(),
  }), { kind: "unavailable" });
  useEffect(() => { void list(); }, []);
  useLayoutEffect(() => {
    if (!panel.current) return;
    panel.current.scrollTop = 0;
    panel.current.focus({ preventScroll: true });
  }, [page]);

  const preview = (ref: string, checkOrder?: true | string) => run("正在核对这句话…",
    () => readSelection(client, m.development, ref, checkOrder),
    checkOrder ? { kind: "unconfirmed", ref } : { kind: "unavailable" });

  const openTask = async (goal: string): Promise<Page> => {
    const linked = { kind: "linked" as const, goal };
    if (!panel.current) return linked;
    try {
      const result = await m.onIntent?.("goal.open:" + goal);
      if (panel.current && result && result.status === "confirmed") {
        m.setSpace("tasks");
        m.setSheetTarget({ kind: "task", id: "live-ws-" + goal });
        m.setMode("sheet");
      }
    } catch { /* The order exists even if its detail could not be read. */ }
    return linked;
  };
  const submit = (item: PersonalPreview) => {
    void run("正在交办，返回不会撤销请求。", async () => {
      const result = await issueSelection(client, m.development, item);
      return result.kind === "linked" ? openTask(result.goal) : result;
    }, { kind: "unconfirmed", ref: item.ref });
  };

  const item = page.kind === "preview" ? page.item : undefined;
  const goal = page.kind === "linked" ? page.goal : item?.goalId;
  return <>
    <div className="scrim" onClick={m.closePersonal} />
    <section className="input-sheet wish-form personal-intake" ref={panel} role="dialog"
      aria-modal="true" aria-label="从个人空间选择" tabIndex={-1}>
      {page.kind === "pending" && <p role="status" className="card-desc">{page.message}</p>}
      {page.kind === "list" && <>
        <h2 className="card-title">从个人空间选择</h2>
        <p className="card-desc">{page.topics.length
          ? "选一条查看原话。确认交办前不会创建工单。"
          : "暂无可选的想法。已隐藏、暂停、撤回的讨论和费用比较不会列在这里。"}</p>
        {page.topics.map(topic => <button key={topic.ref} type="button" className="card wish-row is-collapsed"
          onClick={() => void preview(topic.ref, topic.goalId)}>
          <span className="card-compact-row"><bdi className="card-compact-title">{topic.title}</bdi></span>
        </button>)}
      </>}
      {item && <>
        <h2 className="card-title">{goal ? "个人空间的当前原话" : "确认交办的原话"}</h2>
        <p className="intake-text" dir="auto">{item.text}</p>
        <p className="card-desc">{goal
          ? item.changedSinceOrder ? "交办后改写过这条想法，原工单未变。查看任务可核对当时的原话。" : "这条想法已有工单，不会重复交办。"
          : (item.revised ? "这条想法改写过，只交办当前版本。" : "只交办上面这句话。") +
            "其他想法、讨论记录和提醒都留在个人空间。输入框里的草稿不会提交。"}</p>
        <div>
          <h3 className="card-title">工程项目　<bdi>{item.project}</bdi></h3>
          {item.textIssue && <p role="alert">{item.textIssue} 原话仍在个人空间，未占用工单。</p>}
          {item.textPlan && <>
            <p>把“<bdi>{item.textPlan.before}</bdi>”改成“<bdi>{item.textPlan.after}</bdi>”</p>
            {Object.entries(item.textPlan.matches).map(([name,count]) =>
              <p key={name} className="card-desc"><bdi>{name}</bdi>　{count} 处</p>)}
          </>}
          <p className="card-desc">{item.engineer === "local-text-editor" ? "施工程序" : "工程作者"}　<bdi>{item.engineer}</bdi></p>
          <p className="card-desc">{item.reviewer === "local-text-auditor" ? "复核程序" : "独审员"}　<bdi>{item.reviewer}</bdi></p>
          <p className="card-desc">共 {item.sources} 份{item.engineer === "local-text-editor" ? "文件" : "源码"}，每版最多改 {item.files} 份副本。原件不变。</p>
          <details className="wish-more">
            <summary>查看授权文件</summary>
            {item.paths.map(path => <p key={path} className="card-desc"><bdi dir="ltr">{path}</bdi></p>)}
          </details>
          <p className="card-desc">工单额度 {item.limit} 张，剩余 {item.remaining} 张。
            {!goal && !item.textIssue && (item.remaining > 0 ? "本次占用 1 张。" : "额度已用完，暂时不能交办。")}</p>
          <p className="card-desc">{item.engineer === "local-text-editor" ? textCost : commissionedCost}</p>
        </div>
      </>}
      {page.kind === "unavailable" && <p role="alert">暂时无法查看。请核对连接和这条想法是否仍可分享。</p>}
      {page.kind === "unconfirmed" && <p role="alert">{page.checked
        ? "还没查到原单。请稍后再核对，或返回任务列表查看。"
        : "尚未确认交办结果。请先核对原单，不要重复提交。"}</p>}
      {page.kind === "linked" && <p role="alert">已有关联工单，暂时无法打开。可以再次查看任务。</p>}
      <div className="wish-actions">
        <button type="button" className="btn-ghost" onClick={m.closePersonal}>返回</button>
        {(item || page.kind === "unavailable") &&
          <button type="button" className="btn-ghost" onClick={() => void list()}>重新选择</button>}
        {page.kind === "unconfirmed" &&
          <button type="button" className="btn-primary" onClick={() => void preview(page.ref, true)}>核对原单</button>}
        {goal ? <button type="button" className="btn-primary" onClick={() =>
          void run("正在打开任务…", () => openTask(goal), { kind: "linked", goal })}>查看任务</button>
          : item && !item.textIssue && item.remaining > 0 && <button type="button" className="btn-primary"
            onClick={() => submit(item)}>交办这句话</button>}
      </div>
    </section>
  </>;
}
