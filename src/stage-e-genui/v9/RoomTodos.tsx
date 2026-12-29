import {useEffect, useRef, useState} from "react";
import {BotMark, Icon, shortName} from "./BotMark";
import {titleOf} from "./conversationClient";
import {moment} from "./OrganizationHome";
import type {MuseV9Model} from "./shellModel";

type Props = {m:MuseV9Model};
type Item = {room:string;key:string;person:string|null;text:string;at:number;archived:boolean;
  revision:number;boardVersion:number};
type Page = {version:number;actionAllowed:boolean;total:number;rows:Item[];next:number|null};
const own="mine";

export function TodoLink({m}:Props) {
  const count=m.org.todoCount;
  if (!m.org.enabled || !count) return null;
  if (m.personalSpace && !m.tasks.length) return <RoomTodos m={m} inline/>;
  return <button type="button" className="org-forward todo-entry" onClick={()=>m.org.openTodos()}>
    <span>对话待办</span><small>{count} 项未处理</small><Icon name="chevron" size={15}/></button>;
}

function read(raw:unknown,person:string,before?:number) {
  const p=raw as Page;
  if (p?.version!==1 || p.actionAllowed!==false || !Array.isArray(p.rows) || p.rows.length>32 ||
    !Number.isSafeInteger(p.total) || p.total<p.rows.length || !(p.next===null ||
    Number.isSafeInteger(p.next) && p.next>0 && p.next<(before ?? Number.MAX_SAFE_INTEGER) && p.rows.length) ||
    !p.rows.every(r=>r && typeof r.room==="string" && typeof r.key==="string" &&
      (typeof r.person==="string" || r.person===null) && (!person || r.person===(person===own ? null : person)) &&
      typeof r.archived==="boolean" && typeof r.text==="string" && Number.isSafeInteger(r.at) &&
      Number.isSafeInteger(r.boardVersion) && Number.isSafeInteger(r.revision))) throw Error();
  return p;
}

// Resolve a row against the current room. Editing, completion and undo all
// use the original room board and re-read the full task with its version.
export function RoomTodos({m,inline=false}:Props & {inline?:boolean}) {
  const o=m.org;
  const [person,filter]=useState(inline ? "" : o.todoPerson);
  const versions=o.rooms.filter(r=>r.todoCount).map(r=>r.id+"/"+r.boardVersion+"/"+r.archived).sort().join(" ");
  const [page,render]=useState<Page>();
  const [error,tell]=useState("");
  const [busy,wait]=useState(true);
  const ticket=useRef(0);
  async function load(who:string,prior?:Page) {
    const id=++ticket.current;
    wait(true);tell("");filter(who);
    if (!prior) render(undefined);
    try {
      const raw=await o.overview({overview:true,person:who===own ? null : who || undefined,before:prior?.next});
      if (id!==ticket.current) return;
      const next=read(raw,who,prior?.next ?? undefined);
      const rows=[...(prior?.rows ?? []),...next.rows];
      if ((prior && prior.total!==next.total) || rows.length>next.total ||
          (next.next===null && rows.length!==next.total) || new Set(rows.map(r=>r.room+"/"+r.key)).size!==rows.length) {
        tell("有待办已变动，请刷新再核对。");return;
      }
      render({...next,rows});
    } catch {
      if (id===ticket.current) tell("暂时无法读取对话待办，请刷新再试。");
    } finally {if (id===ticket.current) wait(false);}
  }
  useEffect(()=>{
    void load(person);
    return ()=>{ticket.current++;};
  },[versions]);
  const open=(row:Item)=>{
    const room=o.rooms.find(r=>r.id===row.room);
    if (!room || !room.todoCount || room.boardVersion!==row.boardVersion || room.archived!==row.archived) {
      tell("原话题已变动，请刷新再核对。");o.refreshNow();return;
    }
    o.locateTodo({key:row.key,room:row.room,person});
    o.select(room);
    o.setPanel("todos");
    m.enterAiBook(m.space);
  };
  return <section className="room-board todo-index" aria-label="未处理的对话待办">
    {inline && <h3>对话待办</h3>}
    <select className="org-field" aria-label="按拟请成员筛选" value={person} disabled={busy}
      onChange={e=>void load(e.currentTarget.value)}>
      <option value="">全部成员和自己</option><option value={own}>我来处理</option>
      {o.bots.map(p=><option key={p.id} value={p.id}>拟请{shortName(p)}</option>)}
    </select>
    <div className="rb-bar"><span>{page && page.total+" 项 · "}个人备忘，未派发</span>
      <button type="button" disabled={busy} onClick={()=>{o.refreshNow();void load(person);}}>刷新</button>
    </div>
    {page?.rows.map(r=>{
      const p=o.bots.find(b=>b.id===r.person);
      const room=o.rooms.find(b=>b.id===r.room);
      return <button type="button" className="todo-row" disabled={busy || o.busy} key={r.room+":"+r.key} onClick={()=>open(r)}>
        {p ? <BotMark person={p} chief={p===o.bots[0]} size={34}/> : <strong>{r.person ? "待核" : "我"}</strong>}
        <span><small>{r.person ? "拟请"+shortName(p) : "我来处理"}　{moment(r.at)}</small>
          <bdi>{r.text}</bdi>
          <small>{r.archived && "已归档 · "}{room ? titleOf(room,o.bots) : "原话题待刷新"}</small>
        </span>
        <Icon name="chevron" size={15}/>
      </button>;
    })}
    {error ? <p role="alert" className="org-hint">{error}</p> : busy ? <p role="status">正在读取…</p> :
      !page?.total ? <p className="org-hint">没有未处理的对话待办。点一条消息就能记为待办。</p> :
      page.next && <button type="button" className="org-link" onClick={()=>void load(person,page)}>更早的待办</button>}
  </section>;
}
