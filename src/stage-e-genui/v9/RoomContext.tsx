import {useEffect, useLayoutEffect, useRef, useState} from "react";
import type { MuseV9Model } from "./shellModel";
import { titleOf } from "./conversationClient";
import { command, contextRows, detail, eventTitle, excerptUsage, measured, type ContextDetail,
  type ContextRow, type Operation } from "./roomContext.ts";
import "./styles/room-context.css";

import {FeishuReminder} from "./FeishuReminder";

type Props={m:MuseV9Model; pending?:boolean; room?:string; initial?:boolean};
const date=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});
function shortDate(at:number) {
  const d=new Date(at), today=new Date();
  return d.toDateString()===today.toDateString() ?
    d.toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false}) :
    (d.getFullYear()===today.getFullYear()?"":d.getFullYear()+"/")+(d.getMonth()+1)+"/"+d.getDate();
}
const failText=(e:unknown)=>e instanceof Error && /[一-龥]/.test(e.message) ?
  e.message : "暂时无法核对，请刷新再试。";

function ReadingLine({row}:{row:ContextRow}) {
  const r=row.reading;
  return <p>最后活动 {date(row.updated)}。{row.progress && row.progress+"。"}
    {r && <>最近回复来自 <bdi>{r.name}</bdi>，{date(r.at)}。
      {r.prompt && <>输入 {r.prompt}，输出 {r.completion}，共占 {measured(r)}。</>}
      {excerptUsage(r)}</>}
    {row.reason && row.reason+"。"}
  </p>;
}

function Settings({row,save,locked}:{row:ContextRow; save:(auto:boolean,threshold:number)=>void; locked:boolean}) {
  const [auto,choose]=useState(row.state.auto);
  const [value,edit]=useState(String(row.state.threshold));
  const threshold=Number(value), valid=Number.isInteger(threshold) && threshold>=1 && threshold<=100;
  return <details className="rc-settings">
    <summary>达到 {row.state.threshold}% 时{row.state.auto?"自动压缩":"先问我"}</summary>
    <div className="rc-actions">
      <label>达到 <input type="number" inputMode="numeric" min={1} max={100} value={value}
        aria-label="压缩阈值百分比" onChange={e=>edit(e.target.value)}/> %</label>
      <select aria-label="压缩方式" value={auto?"auto":"ask"} onChange={e=>choose(e.target.value==="auto")}>
        <option value="ask">先问我</option><option value="auto">自动压缩</option>
      </select>
      <button type="button" disabled={!valid || locked || auto===row.state.auto && threshold===row.state.threshold}
        onClick={()=>save(auto,threshold)}>保存设置</button>
    </div>
    <p>{!valid?"请填 1 到 100 的整数。":auto?"保存后立即检查本话题最近一次完整回复，达到提醒线且尚未处理就自动整理。":
      "达到提醒线时，在「待我定」里由你决定。本轮拒绝后不会再提醒。"}</p>
  </details>;
}

export function InspectContext({m,room,viaLead,onChange}:{m:MuseV9Model;room:string;viaLead?:string;
    onChange:(row:ContextRow,note:string)=>void}) {
  const read=useRef(m.org.context);
  read.current=m.org.context;
  // A slow decision in a row that was closed must not dismiss a different
  // room's review or show its confirmation in the newly selected group.
  const mounted=useRef(false);
  useLayoutEffect(()=>{
    mounted.current=true;
    return ()=>{mounted.current=false;};
  },[room,viaLead]);
  const [page,set]=useState<ContextDetail>();
  const [warning,warn]=useState("");
  const [working,busy]=useState(false);
  const [retry,reload]=useState(0);
  useEffect(()=>{
    let live=true;
    warn("");
    void read.current({op:"detail",room,viaLead}).then(raw=>{
      const result=detail(raw,room);
      if (live) set(result);
    }).catch(e=>{if (live) warn(failText(e));});
    return ()=>{live=false;};
  },[room,viaLead,retry]);
  function jump(turn:number) {
    if (!m.org.jump(room,turn)) return;
    if (m.mode==="ai_book") m.forceBookPage(1);
    else m.enterAiBook(m.space);
  }
  async function act(op:Operation,policy?:{auto:boolean;threshold:number}) {
    if (!page || working) return;
    busy(true);
    try {
      const updated=detail(await read.current({...command(page,op,policy),viaLead}),room);
      if (!mounted.current) return;
      if (updated.row.state.n<=page.row.state.n) throw Error();
      set(updated);
      onChange(updated.row,eventTitle[updated.events[0].op]+"。");
    } catch(e) {
      warn(failText(e));
    } finally { busy(false); }
  }
  async function more(before:number) {
    if (!page || working) return;
    busy(true);
    try {
      const old=detail(await read.current({op:"detail",room,before,viaLead}),room);
      if (old.session!==page.session || old.row.state.n!==page.row.state.n || old.events[0]?.n!==before-1)
        throw Error("记录有变化，请刷新查看。");
      set({...page,events:[...page.events,...old.events]});
    } catch(e) {
      warn(failText(e));
    } finally { busy(false); }
  }
  if (warning) return <p role="alert">{warning} <button type="button" onClick={()=>{set(undefined);reload(v=>v+1);}}>刷新记录</button></p>;
  if (!page) return <p role="status">正在核对本话题…</p>;
  const r=page.row,{state,reading}=r;
  const editable=!r.linked && !r.archived;
  const before=page.events.at(-1)?.n;
  return <div className="rc-inspect">
    <ReadingLine row={r}/>
    {reading && <button type="button" onClick={()=>jump(reading.turn)}>查看第 {reading.turn} 轮原文</button>}
    {editable && <>
      {!viaLead && <Settings key={state.n} row={r} locked={working || r.busy}
        save={(auto,threshold)=>void act("policy",{auto,threshold})}/>}
      <p>先保留原文，再摘取最近三轮完整问答。新摘录保留每个人长发言的开头和结尾，省略处用「…」标出。仅在本话题后续回复有空间时带入。水位以实际回复为准。</p>
      {r.pending ? <>
        <p>{state.auto?"自动压缩尚未完成，请核对后决定。":"本次用量已达到提醒线，要压缩吗？"}</p>
        <p>拒绝只跳过这一次整理，后续压缩仍可能包含本轮。</p>
        <div className="rc-actions">
          <button type="button" disabled={working} onClick={()=>void act("approve")}>批准压缩</button>
          <button type="button" disabled={working} onClick={()=>void act("reject")}>本轮拒绝</button>
        </div>
        {reading && <FeishuReminder kind="compression" disabled={working} source={[room,reading.job,reading.at]}/>}
      </> : !viaLead && r.can && state.activeJob!==reading?.job &&
        <button type="button" disabled={working} onClick={()=>void act("manual")}>手动整理</button>}
    </>}
    {r.archived && <p>已归档，恢复后可继续整理。</p>}
    {r.linked && <p>工程关联话题只显示读数。</p>}
    {page.warning && <p role="alert">{page.warning}</p>}
    {page.current && <details open>
      <summary>当前摘录</summary>
      {page.current.rounds.map(round=><div key={round.turn} className="rc-text">
        <button type="button" onClick={()=>jump(round.turn)}>第 {round.turn} 轮原文</button>
        {round.lines.map((line,i)=><p key={i}><bdi>{line.name}</bdi>　<bdi>{line.text}{line.clipped?"…":""}{line.tail}</bdi></p>)}
      </div>)}
    </details>}
    {!viaLead && !!state.active && <>
      <button type="button" disabled={working || r.busy} onClick={()=>void act("withdraw")}>撤回摘录</button>
      <p>撤回后，这些轮次不再自动带入。原文保留，仍可主动引用。</p>
    </>}
    {!!page.events.length && <details>
      <summary>整理记录与依据</summary>
      {page.events.map(e=><div key={e.n} className="rc-record">
        <p>{date(e.at)}　{eventTitle[e.op]}。当时设置为达到 {e.threshold}% 后{e.auto?"自动压缩":"先问我"}。
          {e.reading && (measured(e.reading) || "没有可核对的用量")+"。"}{e.reading && excerptUsage(e.reading)}</p>
        {(e.turns ?? (e.reading?[e.reading.turn]:[])).map(n=>
          <button key={n} type="button" onClick={()=>jump(n)}>第 {n} 轮原文</button>)}
      </div>)}
      {before && before>1 && <button type="button" disabled={working} onClick={()=>void more(before)}>更早的记录</button>}
    </details>}
  </div>;
}

function ContextList({m,pending,room}:Props) {
  const o=m.org, read=useRef(o.context);
  read.current=o.context;
  const [rows,set]=useState<ContextRow[]>();
  const [selected,pick]=useState(room);
  const [error,warn]=useState("");
  const [note,tell]=useState("");
  const [retry,refresh]=useState(0);
  const [limit,show]=useState(24);
  const seq=useRef(0);
  useEffect(()=>{
    const ticket=++seq.current;
    if (!o.rooms.length) {set([]);warn("");return;}
    void read.current({op:"list"}).then(raw=>{
      const next=contextRows(raw);
      if (seq.current===ticket) {set(next);warn("");}
    }).catch(e=>{if(seq.current===ticket) warn(failText(e));});
    return ()=>{seq.current++;};
  },[o.rooms,retry]);
  const names=new Map(o.rooms.map(r=>[r.id,titleOf(r,o.bots)]));
  const visible=rows?.filter(r=>names.has(r.room) && (!room || r.room===room) && (!pending || r.pending));
  if (pending && !error && !note && !visible?.length) return null;
  return <div className="room-context">
    {pending && !!visible?.length && <h3>待我定的上下文压缩</h3>}
    {note && <p role="status">{note}</p>}
    {error ? <p role="alert">{error}</p> : !visible ? <p>正在读本机记录…</p> :
      !visible.length && !pending ? <p>还没有已保存的话题。</p> :
      visible.slice(0,limit).map(r=>{
        const open=selected===r.room;
        return <div key={r.room} className="rc-topic">
          <button type="button" className="rc-title" aria-expanded={open}
            onClick={()=>{tell("");pick(open?undefined:r.room);}}>
            <bdi>{names.get(r.room)}</bdi>
            <span>{measured(r.reading).split("（")[0] || "暂无读数"}</span>
            <time dateTime={new Date(r.updated).toISOString()} aria-label={"最后活动 "+date(r.updated)}>{shortDate(r.updated)}</time>
          </button>
          {open && <InspectContext m={m} room={r.room} key={[r.room,r.state.n,r.revision,r.busy,r.reading?.job,r.archived,r.progress].join("/")}
            onChange={(next,message)=>{
              seq.current++;
              set(old=>old?.map(x=>x.room===next.room?next:x));
              if (pending && !next.pending) m.showToast(message);
              else tell(message);
            }}/>}
        </div>;
      })}
    {visible && visible.length>limit && <button type="button" onClick={()=>show(v=>v+24)}>更多话题</button>}
    {(!pending || !!error) && <button type="button" onClick={()=>{tell("");refresh(v=>v+1);}}>刷新水位</button>}
  </div>;
}

export function RoomContext(props:Props) {
  const [open,expand]=useState(!!props.initial);
  if (!props.m.personalSpace || !props.m.org.enabled) return null;
  if (props.pending) return <ContextList {...props}/>;
  return <details open={open} className="room-context" onToggle={event=>{if(event.currentTarget===event.target) expand(event.currentTarget.open);}}>
    <summary>上下文水位</summary>
    {open && <ContextList {...props} key={props.room}/>}
  </details>;
}
