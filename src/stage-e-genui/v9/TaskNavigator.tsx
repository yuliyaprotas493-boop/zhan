import { useRef, useState } from "react";
import type { WorkbenchView } from "../workbenchFacts";
import type { MuseV9Model } from "./shellModel";
import { plainLine } from "./plainText";
import { filterTasks, queueLabels, taskRow, taskSteps, type TaskRow, type TaskStep } from "./taskNavigation";
import "./styles/taskNavigator.css";

const modes = ["清单", "队列", "谁等谁"] as const;
type Mode = typeof modes[number];
const empty = { query: "", owner: "", status: "" };

function Dependencies({ view }: { view: WorkbenchView }) {
  const steps = taskSteps(view.kernel?.units, view.projectDelivery?.work);
  const [focus, setFocus] = useState<number>();
  const list = useRef<HTMLOListElement>(null);
  const reason = view.projectDelivery?.stopReason || view.development?.summary || view.statusLabel;
  function related(label: string, indices: number[]) {
    return indices.length > 0 && <div className="tn-links">
      <span>{label}</span>
      {indices.map(i => <button type="button" key={i} onClick={() => {
        setFocus(i);
        const row = list.current?.children[i]?.querySelector("button");
        row?.focus({ preventScroll: true });
        requestAnimationFrame(() => row?.scrollIntoView({ block: "center" }));
      }}>{i + 1}. {steps[i].title}（{steps[i].status}）</button>)}
    </div>;
  }
  function links(step: TaskStep) {
    return <div className="tn-related">
      {!step.reported ? <p>未提供这一步的前置关系。</p> :
        !step.upstream.length && !step.missing && <p>没有前置步骤。</p>}
      {step.missing > 0 && <p>{step.missing} 项前置条件无法在当前步骤中定位。</p>}
      {related("前置步骤", step.upstream)}
      {related("后续步骤", step.downstream)}
    </div>;
  }
  return <div className="tn-steps">
    {reason && <p>{plainLine(reason)}</p>}
    {!steps.length ? <p>当前任务未提供步骤和依赖关系。</p> : <>
      <p>{steps.some(s => s.reported) ? "点步骤查看前置和后续。" : "当前只提供了步骤，未提供依赖关系。"}</p>
      <ol ref={list}>
        {steps.map((step, i) => <li key={i}>
          <button type="button" className="tn-step" aria-expanded={focus === i}
            onClick={() => setFocus(focus === i ? undefined : i)}>
            <span>{i + 1}. {step.title}</span><small>{step.status}</small>
          </button>
          {focus === i && links(step)}
        </li>)}
      </ol>
    </>}
  </div>;
}

function TaskLine({ m, row, mode }: { m: MuseV9Model; row: TaskRow; mode: Mode }) {
  const { task, title, owner } = row;
  const expanded = m.expandedId === task.id;
  const view = m.view?.id === task.remoteId ? m.view : null;
  const graph = mode === "谁等谁" && !!view && expanded;
  const context = { kind: "task" as const, id: task.id, title, sub: "", inSheet: false };
  return <article data-card-id={task.id} className="tn-entry">
    <button type="button" className="tn-line" aria-expanded={expanded}
      onClick={e => {
        if (m.cardCtx) return;
        m.handleCardTap("task", task.id);
        if (task.remoteId && e.detail < 2 && !view) void m.openGoal(task.remoteId);
      }}
      onTouchStart={e => m.startCardLongPress(e, context)}
      onTouchMove={m.moveCardLongPress} onTouchEnd={m.cancelPress} onTouchCancel={m.cancelPress}
      onContextMenu={e => { e.preventDefault(); m.setCardCtx(context); }}>
      <bdi>{title}</bdi>
    </button>
    {expanded && <div className="tn-focus">
      <div>
        {(owner || !graph) && <p>{owner && <bdi>{owner}　</bdi>}{!graph && plainLine(task.summary)}</p>}
        <button type="button" aria-haspopup="dialog" onClick={() => {
          if (task.remoteId && !view) void m.openGoal(task.remoteId);
          m.setSheetTarget({ kind: "task", id: task.id });
          m.setMode("sheet");
        }}>查看详情</button>
      </div>
      {graph && <Dependencies key={view.id + view.kernel?.structureDigest} view={view}/>}
      {mode === "谁等谁" && !view && <p>尚未读到这项任务的步骤和依赖关系。</p>}
    </div>}
  </article>;
}

export function TaskNavigator({ m }: { m: MuseV9Model }) {
  const {taskMode:mode,setTaskMode:setMode}=m;
  const [filters, setFilters] = useState(empty);
  const [filtering, setFiltering] = useState(false);
  if (!m.tasks.length || m.personalSpace) return null;
  // Do not retain a previous grant's detail in the interval before m.tasks catches up.
  const available = new Map(m.tasks.map(task => [task.id, task.remoteId]));
  const rows = (m.adapted.isLiveBackend ? m.adapted.tasks : m.tasks)
    .filter(t => available.has(t.id) && available.get(t.id) === t.remoteId)
    .map(t => taskRow(t, !!m.development?.commissioned, m.view));
  if (!rows.length) return null;
  const project = m.projectShelf?.mode === "project" ? m.projectShelf.title : "";
  const visible = filterTasks(rows, filters, project);
  const owners = new Set(rows.map(row => row.owner || "姓名待核"));
  const active = !!(filters.query || filters.owner || filters.status);
  const labels = mode === "队列" ? queueLabels :
    ["未完成", m.development?.commissioned ? "交付核对" : "已完成", "已结束"];

  return <section className="task-navigator" aria-label="任务视图">
    <div className="tn-modes">
      {modes.map(value => <button key={value} type="button" aria-pressed={mode === value}
        onClick={() => {
          const current = m.view && visible.find(row => row.task.remoteId === m.view?.id);
          if (value === "谁等谁" && current) m.setExpandedId(current.task.id);
          setMode(value);
        }}>{value}</button>)}
      <button type="button" aria-expanded={filtering} onClick={() => setFiltering(!filtering)}>
        {active ? "已筛选" : "筛选"}
      </button>
    </div>
    {filtering && <div className="tn-filters">
      <input type="search" placeholder="查找任务、负责人或项目" aria-label="搜索任务"
        value={filters.query} onChange={e => setFilters({ ...filters, query: e.target.value })}/>
      <div>
        <select aria-label="任务状态" value={filters.status} onChange={e => setFilters({ ...filters, status: e.target.value })}>
          <option value="">全部状态</option>
          {queueLabels.filter(label => filters.status === label || rows.some(row => row.queue === label))
            .map(label => <option key={label}>{label}</option>)}
        </select>
        <select aria-label="负责人" value={filters.owner} onChange={e => setFilters({ ...filters, owner: e.target.value })}>
          <option value="">全部负责人</option>
          {filters.owner && !owners.has(filters.owner) && <option value={filters.owner}>原筛选项已不可用</option>}
          {[...owners].map(owner => <option key={owner}>{owner}</option>)}
        </select>
        {active && <button type="button" onClick={() => setFilters(empty)}>清除</button>}
      </div>
      {owners.has("姓名待核") && <p>{owners.size > 1
        ? "只有当前任务提供了负责人姓名。"
        : "暂未核实负责人，点任务读取最新分工。"}</p>}
    </div>}
    {mode === "队列" && <p>按任务状态分组，未提供派工顺序。</p>}
    {mode === "谁等谁" && <p>轻点任务查看内部步骤。未提供任务之间的依赖关系。</p>}
    {!visible.length && <div className="tn-empty">
      <p role="status">没有符合条件的任务。</p>
      <button type="button" onClick={() => setFilters(empty)}>清除筛选</button>
    </div>}
    {labels.map(label => {
      const items = visible.filter(row => (mode === "队列" ? row.queue : row.section) === label);
      return items.length > 0 && <section key={label} className="mv9-task-section">
        <h2 className="mv9-section-label">{label}</h2>
        <div>{items.map(row => <TaskLine m={m} row={row} mode={mode} key={row.task.id}/>)}</div>
      </section>;
    })}
  </section>;
}
