import {useEffect,useRef,useState} from "react";
import {titleOf} from "./conversationClient";
import type {MuseV9Model} from "./shellModel";
import {decisionRequest,decisions,modes,readIncidents,verifyDecision,
  type Decision,type Incident,type IncidentPage} from "./replyIncidents";
import {InspectContext} from "./RoomContext";
import {FeishuReminder} from "./FeishuReminder";
import "./styles/reply-incidents.css";

type Props={m:MuseV9Model;room?:string;lead?:string};
const date=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});
const fail=(e:unknown)=>e instanceof Error && /[一-龥]/.test(e.message) ? e.message : "未能核对中断记录，请刷新后再看。";

function ReplyLine({m,row,locked,settle}:{m:MuseV9Model;row:Incident;locked:boolean;settle:(d:Decision)=>void}) {
  const [choice,choose]=useState<Decision|"">("");
  const unknown=row.state==="unknown", decision=unknown ? "checked" : "stopped";
  return <details className="ri-line">
    <summary>第 {row.turn} 轮　<bdi>{row.name}</bdi>　{unknown ? "结果未知" : "已停止"}</summary>
    <p>{date(row.registered)} 登记{row.finished && "，"+date(row.finished)+" 中断"}。
      {modes[row.mode]}{row.lead && "，当轮负责人"}。</p>
    <p>{unknown ? "回复开始后中断，结果未知，仍计入已用次数。" : "排队时已停止，没有开始回复。"}
      {row.decision && <><br/>{date(row.at)}　我标记为「{decisions[row.decision]}」。</>}</p>
    <button type="button" disabled={locked} onClick={()=>{
      if (!m.org.jump(row.room,row.turn)) return;
      if (m.mode==="ai_book") m.forceBookPage(1);
      else m.enterAiBook(m.space);
    }}>回第 {row.turn} 轮核对</button>
    {!row.decision && <>
      <div className="ri-controls">
        <select aria-label={"第 "+row.turn+" 轮"+row.name+"的处理选择"} disabled={locked} value={choice}
          onChange={e=>choose(e.target.value as typeof choice)}>
          <option value="">选择处理方式</option>
          <option value={decision}>{decisions[decision]}</option>
          <option value="no_retry">{decisions.no_retry}</option>
        </select>
        <button type="button" disabled={locked || !choice} onClick={()=>choice && settle(choice)}>确认并移入历史</button>
      </div>
      <p>只记一次个人决定。不会重试、改动额度或把回复标为已交付。</p>
      <FeishuReminder kind="interruption" disabled={locked} source={[row.room,row.job,row.registered,row.actor]}/>
    </>}
  </details>;
}

function RoomSummary({m,room,page,done}:{m:MuseV9Model;room:string;page:IncidentPage;done:(note:string)=>void}) {
  const s=page.scope,o=m.org,r=o.rooms.find(r=>r.id===room);
  const [review,open]=useState(false);
  if (!r || !s || s.room!==room) return null;
  const lead=s.lead && o.bots.find(p=>p.id===s.lead);
  const meter=s.meter;
  return <div className="ri-scope">
    <p>{r.archived && "已归档。"}{s.lead && <>现任负责人 <bdi>{lead?.name ?? "待核对"}</bdi>。拟请负责人处理 {s.assigned} 项。</>}
      本话题有 {s.tasks} 项待办。</p>
    {s.tasks>0 && <button type="button" onClick={()=>{
      o.select(r);o.setTool(undefined);o.setPanel("todos");
      if (m.mode!=="ai_book") m.enterAiBook(m.space);
    }}>查看话题待办</button>}
    <p>{meter ? "第 "+meter.turn+" 轮最近一次实测水位 "+(100*meter.used/meter.window).toFixed(1)+"%（"+
      meter.used+" / "+meter.window+" 词元）。" : "暂无可核对的水位。"+s.reason+"。"}{s.progress && s.progress+"。"}</p>
    {s.compressionPending && !!s.lead && s.lead===r.lead && <>
      <button type="button" aria-expanded={review} onClick={()=>open(!review)}>
        {review ? "收起待批压缩" : "查看本群待批压缩"}</button>
      {review && <div className="room-context">
        <p>由你决定是否压缩「<bdi>{titleOf(r,o.bots)}</bdi>」的上下文。</p>
        <InspectContext key={s.lead} m={m} room={room} viaLead={s.lead} onChange={(_,note)=>done("「"+titleOf(r,o.bots)+"」"+note)}/>
      </div>}
    </>}
  </div>;
}

function IncidentList({m,room,lead}:Props) {
  const o=m.org;
  const rooms=lead ? o.rooms.filter(r=>r.kind!=="direct" && r.lead===lead) : o.rooms;
  const [topic,pick]=useState("");
  const selected=room ?? (rooms.some(r=>r.id===topic) ? topic : lead ? rooms[0]?.id : undefined);
  const [actor,filter]=useState("");
  const [history,past]=useState(false);
  const [page,set]=useState<IncidentPage>();
  const [error,warn]=useState("");
  const [note,tell]=useState("");
  const [busy,wait]=useState(false);
  const [revision,refresh]=useState(0);
  const request=useRef(o.incidents);
  request.current=o.incidents;
  const seq=useRef(0);
  const query={history,room:selected,actor:actor || undefined};
  const changed=()=>{warn("");tell("");set(undefined);};
  async function load(previous?:IncidentPage) {
    const ticket=++seq.current;
    const q={...query,before:previous?.next ?? undefined};
    try {
      const p=readIncidents(await request.current({op:"list",...q}),q,previous);
      if (seq.current===ticket) {set(p);warn("");}
    } catch(e) {if (seq.current===ticket) warn(fail(e));}
    finally {if (seq.current===ticket) wait(false);}
  }
  useEffect(()=>{
    if (!o.rooms.length || lead && !selected) return;
    void load();
    return ()=>{seq.current++;};
  },[room,lead,selected,actor,history,revision,o.rooms]);
  async function settle(row:Incident,decision:Decision) {
    if (!page || busy || error) return;
    const ticket=++seq.current;
    wait(true);tell("");
    try {
      const raw=await request.current(decisionRequest(page,row,decision));
      verifyDecision(raw,page,row,decision);
      if (ticket!==seq.current) return;
      tell("已记为「"+decisions[decision]+"」，可在处理历史查看。");
      set(undefined);refresh(v=>v+1);o.refreshNow();
    } catch(e) {if (ticket===seq.current) warn(fail(e));}
    finally {if (ticket===seq.current) wait(false);}
  }
  if (!rooms.length) return null;
  if (!selected && !actor && !error && !note && !page?.pending && !page?.settled) return null;
  const visible=page && page.history===history && page.scope?.room===selected &&
    (!lead || page.scope?.lead===lead) && !error;
  const groups=new Map<string,Incident[]>();
  if (visible) for (const r of page.rows) {
    if (!groups.has(r.room)) groups.set(r.room,[]);
    groups.get(r.room)!.push(r);
  }
  const people=selected ? rooms.find(r=>r.id===selected)?.people : undefined;
  const compact=!selected && !actor && !page?.pending && !history && !error;
  return <section className="reply-incidents" aria-label="回复中断记录">
    {!room && !lead && !compact && <h3>中断的回复</h3>}
    {note && <p role="status">{note}</p>}
    {!compact && <div className="ri-controls">
      {!room && <select aria-label="按话题看中断回复" value={selected ?? ""} disabled={busy}
        onChange={e=>{changed();pick(e.target.value);filter("");}}>
        {!lead && <option value="">全部话题</option>}
        {rooms.map(r=><option key={r.id} value={r.id}>{titleOf(r,o.bots)}{r.archived && "（已归档）"}</option>)}
      </select>}
      <select aria-label="按当轮成员看中断回复" value={actor} disabled={busy} onChange={e=>{changed();filter(e.target.value);}}>
        <option value="">全部成员</option>
        {o.bots.filter(b=>!people || people.includes(b.id)).map(b=><option key={b.id} value={b.id}>{b.name}</option>)}
      </select>
    </div>}
    {visible && selected && <RoomSummary m={m} key={selected} room={selected} page={page} done={note=>{
      tell(note);set(undefined);refresh(v=>v+1);o.refreshNow();
    }}/>}
    {lead && page && page.scope?.lead!==lead && !error && <p role="status">负责人已变化，请刷新当前群。</p>}
    {error ? <p role="alert">{error}</p> : visible && <>
      <div className="ri-controls">
        {!compact && <button type="button" aria-pressed={!history} disabled={busy}
          onClick={()=>{if (history) {changed();past(false);}}}>待我定（{page.pending}）</button>}
        <button type="button" disabled={busy} aria-pressed={history}
          onClick={()=>{if (!history) {changed();past(true);}}}>{compact && "回复中断 · "}处理历史（{page.settled}）</button>
      </div>
      {[...groups].map(([id,rows])=>{
        const topic=o.rooms.find(r=>r.id===id);
        return <div key={id}>
          {!selected && <h4><bdi>{topic ? titleOf(topic,o.bots) : "原话题"}</bdi>{topic?.archived && "（已归档）"}</h4>}
          {rows.map(row=><ReplyLine m={m} key={row.proof ?? row.n} row={row} locked={busy || o.busy}
            settle={decision=>void settle(row,decision)}/>)}
        </div>;
      })}
      {page.next && <button type="button" disabled={busy} onClick={()=>{wait(true);void load(page);}}>查看更早的记录</button>}
    </>}
    {!compact && <button type="button" disabled={busy} onClick={()=>{changed();refresh(v=>v+1);}}>刷新记录</button>}
  </section>;
}

export function ReplyIncidents(props:Props) {
  const [open,expand]=useState(false);
  const {m,room,lead}=props;
  if (!m.personalSpace || !m.org.enabled) return null;
  if (!room && !lead) return <IncidentList {...props}/>;
  if (lead && !m.org.rooms.some(r=>r.kind!=="direct" && r.lead===lead)) return null;
  return <details className="reply-incidents" onToggle={e=>{if (e.target===e.currentTarget) expand(e.currentTarget.open);}}>
    <summary>{lead ? "负责的群与中断回复" : "负责人、待办与中断回复"}</summary>
    {open && <IncidentList key={room ?? lead} {...props}/>}
  </details>;
}
