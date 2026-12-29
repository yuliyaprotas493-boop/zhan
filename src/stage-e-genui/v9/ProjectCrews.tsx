import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon, SwarmMark } from "./BotMark";
import { localTextProject, type ProjectShelf, type ShelfItems } from "../projectShelf";
import type { WorkbenchView } from "../workbenchFacts";
import { incompleteOrders, OrderSummary, useIdeaOrders } from "./IdeaOrders";
import { deliveryStages, progressLine, workLines } from "./orderProgress";
import { plainLine, searchText } from "./plainText";
import type { MuseV9Model } from "./shellModel";
import "./styles/projectCrews.css";

type Personal = Extract<ProjectShelf, {mode:"personal"}>;
type Project = ShelfItems["items"][number];
type Props = { m: MuseV9Model; query: string };
type Row = { id: string; title: string; body: ReactNode; select?: () => void; open?: () => void };

function CrewList({m,title, rows}: {m:MuseV9Model;title: string; rows: Row[]}) {
  const [selected, select] = useState<string>();
  const [all, showAll] = useState(false);
  const trigger = useRef<HTMLButtonElement|null>(null);
  const area = useId();
  const wide = m.split && m.crewSlot;
  const visible = all ? rows : rows.slice(0,4);
  const activeRow=visible.find(r=>r.id===selected);
  const aside = wide && m.mode==="idle" && activeRow;
  const {enterAiBook,space,bookPage} = m;
  const leave = useCallback(()=>{
    select(undefined);
    trigger.current?.focus({preventScroll:true});
    // Keep the same discussion when the split pane later becomes a single view.
    enterAiBook(space,bookPage);
  },[enterAiBook,space,bookPage]);
  useEffect(()=>{
    if (m.mode==="ai_book" || !activeRow) select(undefined);
  },[m.mode,activeRow?.id]);
  useEffect(()=>{
    if (!aside || m.org.panel) return;
    const key = (event:KeyboardEvent) => {
      if(event.key==="Escape" && !event.defaultPrevented && !event.isComposing) {
        event.preventDefault();
        leave();
      }
    };
    window.addEventListener("keydown",key);
    return ()=>window.removeEventListener("keydown",key);
  },[!!aside,m.org.panel,leave]);
  if (!rows.length) return null;
  return <section className="project-crews" aria-label={title}>
    <h3><bdi>{title}</bdi></h3>
    <ul>{visible.map(row => {
      const active = selected === row.id;
      return <li key={row.id}>
        <button type="button" className="crew-title" aria-expanded={active} aria-controls={active ? area : undefined}
          onClick={event => {
            if (event.detail > 1) return;
            trigger.current=event.currentTarget;
            if (active && aside) return leave();
            if (wide) m.setMode("idle");
            select(active ? undefined : row.id);
            if (!active) row.select?.();
          }} onDoubleClick={row.open}>
          <SwarmMark size={26}/><bdi>{row.title}</bdi><span aria-hidden="true">›</span>
        </button>
        {active && !wide && <div className="crew-body" id={area}>{row.body}</div>}
      </li>;
    })}</ul>
    {aside && wide && createPortal(<section className="project-crews crew-stage" aria-label="工程分工" id={area}
      key={aside.id} onClick={e=>e.stopPropagation()}>
      <button type="button" className="crew-exit" onClick={leave}><Icon name="back" size={15}/>回到对话</button>
      <h3><SwarmMark size={24}/>{title}</h3>
      <h2><bdi>{aside.title}</bdi></h2>
      <div className="crew-body">{aside.body}</div>
    </section>,wide)}
    {rows.length > 4 && <button type="button" aria-expanded={all} onClick={() => showAll(!all)}>
      {all ? "收起列表" : "再看 " + (rows.length - 4) + " 项"}
    </button>}
  </section>;
}

// A grant change invalidates both the displayed projection and any outstanding read.
function useShelfRead<T>(read: () => Promise<T>) {
  const [snapshot, setSnapshot] = useState<{read: typeof read; value: T | null}>();
  useEffect(() => {
    let closed = false;
    queueMicrotask(async () => {
      if (closed) return;
      try {
        const value = await read();
        if (!closed) setSnapshot({read, value});
      } catch {
        if (!closed) setSnapshot({read, value:null});
      }
    });
    return () => { closed = true; };
  }, [read]);
  return snapshot?.read === read ? snapshot.value : undefined;
}

const continuation = {
  queued:"待处理", working:"办理中", waiting:"等待工程回件", attention:"需进工程查看",
  returned:"已有回件，请进工程核对", stopped:"已停止续办",
};

function Assignment({client, project}: {client: Personal; project: Project}) {
  // Only inspect the expanded project. No switch, consent or handoff from this list.
  const read = useCallback(async () => {
    const preview = await client.inspect(project.id);
    if (preview.id !== project.id || preview.title !== project.title || preview.orders !== project.orders ||
        preview.files.length !== project.sources) return null;
    const batch = await client.watch?.read().catch(() => null);
    const row = batch?.items.find(item => item.id === project.id && item.title === project.title);
    return {local:localTextProject(preview), used:preview.orders - preview.remaining, row,
      missing:batch === null || (!row && !!batch?.blocked)};
  }, [client, project]);
  const assignment = useShelfRead(read);
  if (assignment === undefined) return <p role="status">正在核对工程分工…</p>;
  if (!assignment) return <p role="status">暂时无法核对工程分工。</p>;
  return <>
    <p>{assignment.local ? "本机程序修订文字，独立程序逐字复核。" : "工程作者负责修改，独审员独立核验。"}</p>
    <p>授权 {project.sources} 份原件，已用 {assignment.used}/{project.orders} 张工单额度。</p>
    {assignment.row && <p>展开时核对了 {assignment.row.orders} 张续办工单，收到 {assignment.row.returned} 张回件。
      {continuation[assignment.row.phase]}</p>}
    {assignment.missing && <p>暂时无法核对续办进展。</p>}
  </>;
}

function PersonalCrews({m, client, query}: Props & {client: Personal}) {
  const read = useCallback(() => client.list(), [client]);
  const shelf = useShelfRead(read);
  const topics = useMemo(() => m.topics.items.filter(t => !t.hidePreview && t.status === "open"), [m.topics.items]);
  const reader = m.discussions && !m.topics.error ? client.followUps : undefined;
  const orders = useIdeaOrders(reader, topics);
  const projects = new Map(shelf?.items.map(project => [project.id, project]));
  const byProject = new Map<string, ReactNode[]>();
  const matches = new Set<string>();
  // useIdeaOrders already checks topic revisions. Join only exact project identities.
  for (const topic of topics) {
    for (const item of orders?.byTopic.get(topic.id) ?? []) {
      if (projects.get(item.id)?.title !== item.title) continue;
      const label = item.changed ? "查看旧单所在的讨论" : plainLine(topic.text) || "查看原讨论";
      if (searchText(label).includes(query)) matches.add(item.id);
      const rows = byProject.get(item.id) ?? [];
      rows.push(<div key={topic.id} className="crew-order">
        <button type="button" aria-haspopup="dialog" onClick={() => {
          m.setSheetTarget({kind:"discussion", id:topic.id});
          m.setMode("sheet");
        }}><bdi>{label}</bdi></button>
        <OrderSummary item={item}/>
      </div>);
      byProject.set(item.id, rows);
    }
  }
  const rows = [...projects.values()].filter(p => matches.has(p.id) || searchText(p.title).includes(query))
    .map(project => ({
      id:project.id, title:project.title, open:m.openShelf,
      body:<>
        <Assignment client={client} project={project}/>
        {byProject.get(project.id)}
        <button type="button" aria-haspopup="dialog" onClick={m.openShelf}>进入工程项目</button>
      </>,
    }));
  if (query && !rows.length && shelf && !shelf.blocked && !orders?.incomplete) return null;
  return <>
    <CrewList m={m} title="已授权工程" rows={rows}/>
    <div className="project-crews">
      {shelf === undefined && <p role="status">正在查看工程…</p>}
      {shelf === null || !!shelf?.blocked || orders?.incomplete || (client.followUps && m.topics.error)
        ? <p role="status">{incompleteOrders}</p> : null}
      {!rows.length && <button type="button" aria-haspopup="dialog" onClick={m.openShelf}>工程项目</button>}
    </div>
  </>;
}

type Person = {id:string; name:string};
function Member({m, person}: {m: MuseV9Model; person: Person}) {
  const name = <bdi>{plainLine(person.name)}</bdi>;
  return m.members && person.id ? <button type="button" onClick={() => {
    m.setSheetTarget(null);
    m.setMemberFocus(person.id);
    m.setMode("drawer");
  }}>{name}</button> : name;
}

function Field({m, view}: {m: MuseV9Model; view: WorkbenchView}) {
  const delivery = view.projectDelivery;
  const work = delivery?.work;
  const chain = work?.responsibility;
  const change = view.development;
  const stages = deliveryStages(view);
  const participants = delivery?.participants?.filter(person => person.receipts > 0) ?? [];
  const owner = (view.executionFacts as {owner?:string} | undefined)?.owner;
  const lead = participants.find(person => person.id === owner);
  const waiting = chain && (chain.next === "reviewInputs" || chain.next === "reviewSummary");
  const outcome = (delivery ? delivery.verified : view.deliverable?.present)
    && m.adapted.deliverables.find(row => row.id === "live-del-" + view.id);
  return <>
    <p role="status">{plainLine(progressLine(view))}</p>
    {stages && <ol className="crew-stages" aria-label={stages.label}>
      {stages.steps.map((s,i)=><li key={s} data-done={i<stages.done}>
        {i<stages.done ? <Icon name="check" size={15}/> : <span>{i+1}</span>}{s}
      </li>)}
    </ol>}
    {!delivery && view.kernel.unitCount > 0 && <p>已完成 {view.kernel.doneCount}/{view.kernel.unitCount} 步</p>}
    {delivery?.stopReason && <p>{plainLine(delivery.stopReason)}</p>}
    {delivery?.ownerReturn?.status === "returned" && <p>退回原因　{plainLine(delivery.ownerReturn.reason)}</p>}
    {lead && <p>负责人　<Member m={m} person={lead}/></p>}
    {!lead && typeof owner === "string" && /[一-龥]/.test(owner) && owner !== "执行者待核" &&
      <p>负责人　{plainLine(owner)}</p>}
    {change && <>
      {change.commissioned && <p>{m.development?.commissioned && m.development.localText
        ? "本机程序修订，独立程序复核" : "受托工程作者修改，独审员核验"}</p>}
      {change.feedback && !change.review && <p>独审退回意见　{plainLine(change.feedback)}</p>}
      {change.review && <p>独审意见　{plainLine(change.review)}</p>}
      {change.roles.length > 0 && <details>
        <summary>交办时的席位分工</summary>
        {change.roles.map(role => <p key={role.role}>
          <strong>{plainLine(role.role)}</strong>
          {role.name && role.name !== role.role && <>　<bdi>{plainLine(role.name)}</bdi></>}　{plainLine(role.duty)}
        </p>)}
      </details>}
    </>}
    {work && workLines(work, view.status === "awaiting_review" && !view.paused).map(line => <p key={line}>{line}</p>)}
    {chain && <>
      {chain.checkers.map(p => <p key={p.id}><Member m={m} person={p}/>　已核验 {p.checked} 份</p>)}
      <p><Member m={m} person={chain.summary}/>　{chain.summary.done ? "已提交汇总" : "负责汇总，尚未提交"}</p>
      <p>独审通过 {chain.review.approvedInputs}/{work.inputCount} 份原件{chain.review.approvedSummary && "，汇总已通过"}</p>
      {waiting && (delivery.trialNoSigner || !chain.review.keyConfigured) && <p>当前没有可签署的独审员。</p>}
    </>}
    {!chain && participants.map(p => <p key={p.id}><Member m={m} person={p}/>　已提交 {p.receipts} 份回执</p>)}
    {outcome && m.deliverables.some(row => row.id === outcome.id) && <button type="button"
      aria-haspopup="dialog" onClick={() => {
        m.setSheetTarget({kind:"deliverable", id:outcome.id});
        m.setMode("sheet");
      }}>查看成果</button>}
  </>;
}

export function ProjectCrews({m, query}: Props) {
  if (!m.adapted.isLiveBackend) return null;
  const term = searchText(query);
  const shelf = m.projectShelf;
  if (m.personalSpace) return shelf?.mode === "personal" && !m.isMainInert
    ? <PersonalCrews m={m} client={shelf} query={term}/> : null;
  const project = shelf?.mode === "project" ? shelf.title : "";
  const available = new Map(m.tasks.map(task => [task.id, task.remoteId]));
  const rows: Row[] = [];
  for (const task of m.adapted.tasks) {
    const goal = task.remoteId;
    if (!goal || available.get(task.id) !== goal) continue;
    const view = m.view?.id === goal ? m.view : null;
    const title = plainLine(task.title) || "查看工单";
    if (term && ![project, title, ...(view?.development?.roles.flatMap(r => [r.role, r.name]) ?? []),
      ...(view?.projectDelivery?.participants?.map(p => p.name) ?? [])].some(s => s && searchText(s).includes(term))) continue;
    const open = () => {
      m.setSheetTarget({kind:"task", id:task.id});
      m.setMode("sheet");
    };
    rows.push({id:task.id, title, open, select:() => {
      if (!view && m.onIntent) void m.openGoal(goal);
    }, body:<>
      {view ? <Field m={m} view={view}/> : <p>{plainLine(task.summary)}</p>}
      <button type="button" aria-haspopup="dialog" onClick={open}>查看工单现场</button>
    </>});
  }
  if (!rows.length && project && searchText(project).includes(term)) return <div className="project-crews">
    <button type="button" onClick={() => m.setSpace("tasks")}><bdi>{project}</bdi></button>
  </div>;
  return <CrewList m={m} title={project || "工单现场"} rows={rows}/>;
}
