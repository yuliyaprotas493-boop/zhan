import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import type { Quote, Room } from "./conversationClient";
import { confirmed, destination, draftFor, handoffName, handoffOrder, handoffTitle, readHandoffs, readMemberHandoffs, recipients,
  type Exchange, type HandoffPage, type MemberPage } from "./roomHandoffs.ts";
import "./styles/room-handoffs.css";

type Props={m:MuseV9Model};
const date=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});

export function HandOffTo({m,source,disabled,done}:Props & {source:Quote; disabled:boolean; done:()=>void}) {
  const o=m.org, room=o.current;
  if (!m.personalSpace || !room || room.kind==="direct" || o.saved?.goal || o.saved?.archived) return null;
  const choices=recipients(room,source,o.turns,o.bots);
  if (!choices.length) return null;
  return <select className="rh-send" aria-label="我点名交给另一位成员" value=""
    disabled={disabled || !!o.draft.quote || !!o.draft.origin} onChange={e=>{
      const draft=draftFor(source,e.target.value,choices,!!(o.draft.text || o.draft.titles?.length));
      if (!draft || disabled || o.draft.quote || o.draft.origin) return;
      o.edit(draft);
      done();
      m.showToast(o.usage?.model?"已引用并点名，核对草稿后发送。":"已放入草稿，尚未发送。请先连接本机模型。");
    }}>
    <option value="" disabled>我点名交给…</option>
    {choices.map(p=><option key={p.id} value={p.id}>{p.name}
      {o.bots.some(b=>room.people.includes(b.id) && b.id!==p.id && b.name===p.name) ?
        "（成员 "+(room.people.indexOf(p.id)+1)+"，"+p.purpose.slice(0,24)+"）" : ""}
    </option>)}
  </select>;
}

export function HandoffOrder({m,mode,advisers}:Props & {mode:"relay"|"brief";advisers?:string[]}) {
  const o=m.org, room=o.current;
  if (!m.personalSpace || !room || room.kind==="direct" || o.saved?.archived) return null;
  const lead=o.saved?.lead ?? room.people[0];
  const people=handoffOrder(advisers?[...advisers,lead]:room.people,lead,mode);
  if (!people.length) return null;
  const member=(id:string)=>o.bots.find(p=>p.id===id);
  return <details className="rh-order" key={room.id+mode}>
    <summary>{advisers && <>{advisers.map(id=>member(id)?.name.split("（")[0]).join("、")} → </>}负责人 <bdi>{member(lead)?.name ?? "待核对"}</bdi>{mode==="relay"?"先答，查看接力顺序":"汇总，查看分工"}</summary>
    {advisers && <p>根据本次问题和本群职责匹配，最多两人。没有直接匹配时请一人补充。仅在本群研讨，不做审批。</p>}
    <p>{mode==="relay"?"每人接到前面所有人的本轮意见，再按自己的职责回答。":
      "成员各自回答，最后由负责人核对所有意见并汇总。"}共需 {people.length} 次回复。</p>
    {people.map((id,i)=><p key={id}>{i+1}　<bdi>{member(id)?.name}</bdi>　{mode==="brief" && id===lead ?
      "核对意见，指出分歧，给出建议和下一步。" : member(id)?.purpose || "尚未读取职责"}</p>)}
    {o.saved && <button type="button" className="org-link" onClick={()=>o.setPanel("handoff")}>交接负责人</button>}
  </details>;
}

function Round({row,jump,people}:{row:Exchange; jump:(turn:number)=>void; people:string[]}) {
  const {members,mode}=row;
  const lead=mode==="brief"?members.at(-1):mode==="relay"?members[0]:undefined;
  const participants=members.flatMap(p=>[p,...p.links]);
  const name=(p:{actor:string;name:string})=>participants.some(s=>s.actor!==p.actor && s.name===p.name) ?
    p.name+"（成员 "+(people.indexOf(p.actor)+1)+"）" : p.name;
  const type=mode==="relay"?"群内接力":mode==="brief"?"负责人汇总":"引用转交";
  return <details className="rh-round">
    <summary>第 {row.turn} 轮　{type}　<bdi>{row.question}</bdi>{row.clipped?"…":""}</summary>
    <p>{date(row.at)} 发起。{lead && <>当轮负责人为 <bdi>{name(lead)}</bdi>。</>}核对到 {confirmed(row)} 次转交。</p>
    {members.map(p=><div className="rh-destination" key={p.actor}>
      <p><strong><bdi>{name(p)}</bdi></strong>　{destination(p)}</p>
      <p>{p.assignment?"当轮分工　"+p.assignment:"成员职责　"+p.purpose}</p>
      {p.links.map(link=><div key={link.turn+"-"+link.actor} className="rh-source">
        {link.at===null ? <p>未取得 <bdi>{name(link)}</bdi> 的完整意见。</p> :
          <button type="button" onClick={()=>jump(link.turn)}>
            <span>第 {link.turn} 轮　<bdi>{name(link)}</bdi> → <bdi>{name(p)}</bdi></span>
            <small><bdi>{link.preview}</bdi>{link.clipped?"…":""}</small>
          </button>}
      </div>)}
      {p.received!==null && <p>{date(p.received)} 开始本机调用，{date(p.at!)} 收到回复。</p>}
      {p.state==="answered" && <button type="button" onClick={()=>jump(row.turn)}>回第 {row.turn} 轮看{name(p)}的回复</button>}
    </div>)}
  </details>;
}

function MemberRows({m,data,jump}:Props & {data:MemberPage; jump:(room:string,turn:number)=>void}) {
  const o=m.org;
  return <>
    <p>仅看我发起的本机群聊和蜂群。完整意见进入本机调用并取得回复，才算已核对。</p>
    {data.rows.map(row=>{
      const room=o.rooms.find(r=>r.id===row.room);
      if (!room || room.goal!=null || room.kind==="direct" || !room.people.includes(data.actor)) return null;
      return <div className="rh-destination" key={row.job}>
        <p><strong><bdi>{handoffTitle(room,data.actor,o.rooms)}</bdi> · 第 {row.turn} 轮</strong>{room.archived && "（已归档）"}</p>
        <p>{row.actor===data.actor?"转给该成员":"转出该成员的意见"} · {destination(row)}</p>
        {row.links.map(link=><div className="rh-source" key={link.actor+"-"+link.turn}>
          <p><bdi>{handoffName(room,link)}</bdi> → <bdi>{handoffName(room,row)}</bdi>{link.at===null && "（尚无完整来源）"}</p>
          {link.at!==null && link.turn!==row.turn &&
            <button type="button" onClick={()=>jump(row.room,link.turn)}>看来源 · 第 {link.turn} 轮</button>}
        </div>)}
        <p>{date(row.started)} 发起。{row.received!==null && <>{date(row.received)} 开始本机调用，{date(row.at!)} 收到回复。</>}</p>
        <button type="button" onClick={()=>jump(row.room,row.turn)}>看转交 · 第 {row.turn} 轮</button>
      </div>;
    })}
  </>;
}

function History({m,room,actor,revision}:Props & {revision?:string} & ({room:Room;actor?:never}|{actor:string;room?:never})) {
  const o=m.org, read=useRef(o.handoffs);
  read.current=o.handoffs;
  const [result,set]=useState<HandoffPage|MemberPage|Error>();
  const data=result instanceof Error ? undefined : result;
  const error=result instanceof Error ? result.message : "";
  const working=result===undefined;
  const [before,older]=useState<number>();
  const [retry,refresh]=useState(0);
  const status=before ? undefined : revision ?? room?.jobs.map(j=>j.state).join("/");
  useEffect(()=>{
    let live=true;
    set(undefined);
    void read.current(room ? {room:room.id,before} : {actor,before}).then(raw=>{
      const page=room ? readHandoffs(raw,room,before) : readMemberHandoffs(raw,actor,o.rooms,before);
      if (live) set(page);
    }).catch(e=>{
      if(live) set(e instanceof Error && /[一-龥]/.test(e.message) ? e : new Error("暂时无法核对转交记录。"));
    });
    return ()=>{live=false;};
  },[room?.id,room?.updated,room?.revision,status,actor,before,retry]);
  const jump=(id:string,turn:number)=>{
    if (!o.jump(id,turn)) return;
    if (m.mode==="ai_book") m.forceBookPage(1);
    else m.enterAiBook(m.space);
  };
  return <div>
    {error ? <p role="alert">{error}</p> : working ? <p role="status">正在核对…</p> :
      !data?.rows.length ? <p>{actor ? "本页没有该成员的转交记录。" : "还没有成员转交。点一条成员回复可引用并点名交给另一人。"}</p> :
      "actor" in data ? <MemberRows m={m} data={data} jump={jump}/> :
      <>
        <p>本页已核对 {data.rows.reduce((n,row)=>n+confirmed(row),0)} 次转交。每条意见进入一位成员的本机模型并取得完整回复计一次，均回到本话题。</p>
        {data.rows.map(row=><Round row={row} jump={turn=>jump(room.id,turn)} people={room.people} key={row.turn}/>)}
      </>}
    <div className="rh-controls">
      <button type="button" disabled={working} onClick={()=>{set(undefined);older(undefined);refresh(n=>n+1);}}>
        {before?"回到最新":"刷新回执"}
      </button>
      {!error && data?.next && <button type="button" disabled={working} onClick={()=>{set(undefined);older(data.next!);}}>更早的转交</button>}
    </div>
  </div>;
}

export function MemberHandoffs({m,actor}:Props & {actor:string}) {
  const [open,show]=useState(false);
  const rooms=m.org.rooms.filter(r=>r.kind!=="direct" && r.goal==null && r.people.includes(actor));
  if (!m.personalSpace || !m.org.enabled || !rooms.length) return null;
  // WorkbenchApp rekeys the entire shell on session change or withdrawal.
  // The same member's older page must survive unrelated queue updates.
  const revision=open ? rooms.map(r=>[r.id,r.revision,r.updated,...r.jobs.map(j=>j.state)].join("/")).join("|") : "";
  return <details className="room-handoffs" onToggle={e=>show(e.currentTarget.open)}>
    <summary>成员转交记录</summary>
    {open && <History m={m} actor={actor} key={actor} revision={revision}/>}
  </details>;
}

export function RoomHandoffs({m}:Props) {
  const [open,show]=useState(false);
  const room=m.org.saved;
  if (!m.personalSpace || !m.org.enabled || !room || room.kind==="direct" || room.goal) return null;
  return <details className="room-handoffs" onToggle={e=>{if(e.currentTarget===e.target)show(e.currentTarget.open);}}>
    <summary>成员转交与回执</summary>
    {open && <History m={m} room={room} key={room.id}/>}
  </details>;
}
