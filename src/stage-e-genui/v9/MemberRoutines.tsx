import {useEffect, useLayoutEffect, useRef, useState} from "react";
import {ConversationError} from "./conversationClient";
import type {MembersClient} from "./membersClient";
import type {MuseV9Model} from "./shellModel";
import {kinds, routines, titles, type Change, type Kind, type LeadLink, type Routines, type Schedule} from "./memberRoutines";
import "./styles/member-routines.css";

const week = Array.from("一二三四五六日");
const stamp = (ms:number) => new Date(ms).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false});
function cadence(s:Schedule) {
  if (s.type==="interval") return "每隔 "+s.hours+" 小时";
  return (s.type==="daily" ? "每天" : "每周"+week[s.day-1])+" "+s.time;
}

function Editor({initial, busy, save, cancel}:{initial:Schedule|null;busy:boolean;
  save:(s:Schedule)=>void;cancel:()=>void}) {
  const [type,select] = useState(initial?.type ?? "daily");
  const [time,clock] = useState(initial && initial.type!=="interval" ? initial.time : "09:00");
  const [day,weekday] = useState(initial?.type==="weekly" ? initial.day : 1);
  const [hours,interval] = useState(String(initial?.type==="interval" ? initial.hours : 24));
  return <form onSubmit={e=>{
    e.preventDefault();
    if (!busy) save(type==="interval" ? {type,hours:Number(hours)} : type==="weekly" ? {type,time,day} : {type,time});
  }}>
    <select aria-label="例程周期" value={type} disabled={busy} onChange={e=>select(e.target.value as Schedule["type"])}>
      <option value="daily">每天</option><option value="weekly">每周</option><option value="interval">按小时间隔</option>
    </select>
    {type==="weekly" && <select aria-label="星期" disabled={busy} value={day} onChange={e=>weekday(+e.target.value)}>
      {week.map((d,i)=><option key={d} value={i+1}>星期{d}</option>)}
    </select>}
    {type==="interval" ? <label>每隔多少小时
      <input type="number" required min={1} max={168} step={1} disabled={busy} value={hours} onChange={e=>interval(e.target.value)}/>
    </label> : <input aria-label="例程时刻（北京时间）" type="time" required disabled={busy} value={time} onChange={e=>clock(e.target.value)}/>}
    {!initial && <small>首次保存后默认暂停，启用才会自动运行。</small>}
    <div className="member-actions">
      <button type="submit" disabled={busy}>保存例程</button>
      <button type="button" disabled={busy} onClick={cancel}>取消</button>
    </div>
  </form>;
}

function Sources({m,link}:{m:MuseV9Model;link:LeadLink}) {
  const o = m.org, room = o.rooms.find(r=>r.id===link.room);
  if (!room) return <small>暂时无法定位原话题，请刷新。</small>;
  const go = (turn?:number) => {
    if (turn) {
      if (!o.jump(link.room,turn)) return;
    } else {
      o.select(room);o.setTool(undefined);o.setPanel(undefined);
    }
    if (m.mode==="ai_book") m.forceBookPage(1);
    else m.enterAiBook(m.space);
  };
  const targets = new Map<number,string[]>();
  for (const [name,turn] of [["待核对",link.marked],["中断",link.interrupted],["水位",link.meter]] as const) {
    if (turn) targets.set(turn,[...targets.get(turn)??[],name]);
  }
  return <div className="member-actions">
    <button type="button" disabled={o.busy} onClick={()=>go()}>{room.archived ? "查看归档话题" : "回到话题"}</button>
    {[...targets].map(([turn,names])=><button key={turn} type="button" disabled={o.busy} onClick={()=>go(turn)}>
      {names.join("、")} · 第 {turn} 轮
    </button>)}
  </div>;
}

export function MemberRoutines({id,client,m,onChanged}:{id:string;client:MembersClient;m?:MuseV9Model;onChanged?:()=>void}) {
  const [open,expand] = useState(false);
  const [kind,choose] = useState<Kind>("todos");
  const [view,show] = useState<Routines>();
  const [editing,edit] = useState(false);
  const [busy,wait] = useState(false);
  const [message,tell] = useState("");
  const [fresh,checked] = useState(false);
  const [all,reveal] = useState(false);
  const pending = useRef(false);
  const item = view?.items[kind];
  async function load(change?:Change,selected=kind) {
    if (pending.current) return;
    pending.current = true;
    wait(true); tell(""); checked(false);
    try {
      const next = await routines(client,id,change && item ? {...change,kind,stamp:item.stamp} : undefined,selected==="lead");
      show(next);checked(true);
      if (change) {
        edit(false);
        onChanged?.();
        tell(({save:"例程已保存。",enable:"定时运行已启用。",pause:"已暂停自动运行。",run:"已运行，结果见下方。"})[change.action]);
      } else if (editing && next.items[kind].stamp!==item?.stamp) tell("已读取新计划，请核对后再保存草稿。");
    } catch (e) {
      if (e instanceof ConversationError && e.denied) {
        show(undefined); edit(false); tell("当前空间授权已失效。");
      } else tell(e instanceof ConversationError ? e.message : "暂时无法确认结果，请刷新例程。");
    } finally {wait(false);pending.current=false;}
  }
  return <section className="member-routines" aria-label="成员例程">
    <button className="member-link" type="button" disabled={busy} aria-expanded={open} onClick={()=>{
      expand(!open); if (!open) void load();
    }}>定时例程</button>
    {open && <>
      <p>可离线使用，不调用模型，不产生费用。只在本机个人空间服务运行时按北京时间执行，重开后只补最近一期。</p>
      {view && item && <>
        <select aria-label="例程内容" disabled={busy||editing} value={kind} onChange={e=>{
          const selected=e.target.value as Kind;
          choose(selected);tell("");reveal(false);
          if (selected==="lead") void load(undefined,selected);
        }}>
          {kinds.map(k=><option key={k} value={k}>{titles[k]}</option>)}
        </select>
        <small>{kind==="todos" ? "包括归档话题中分配给这位成员的待办。" :
          kind==="review" ? "列出标记待核实的回复和未确认的中断。" : "只读汇总现任负责的未归档群聊和蜂群。例程不会确认中断或批准压缩。"}</small>
        <small>保留最近十次运行结果，每次最多记录十条。</small>
        {view.unavailable && <p role="alert">定时服务暂不可用，请刷新核对。</p>}
        {!view.active && <p>这位成员已停用，不能运行例程。</p>}
        {item.schedule && <p>{cadence(item.schedule)}。{item.next ?
          (view.active && !view.unavailable ? "下次 "+stamp(item.next) : "计划待核对。") : "已暂停自动运行。"}</p>}
        {editing && view.active ? <Editor initial={item.schedule} busy={busy} cancel={()=>edit(false)}
          save={schedule=>void load({action:"save",schedule})}/> :
          <div className="member-actions">
            {view.active && <button type="button" disabled={busy} onClick={()=>{edit(true);tell("");}}>
              {item.schedule ? "修改时间" : "新建例程"}</button>}
            {item.schedule && (view.active || item.next!==null) && <button type="button" disabled={busy}
              onClick={()=>void load({action:item.next ? "pause" : "enable"})}>{item.next ? "暂停" : "启用"}</button>}
            {item.schedule && view.active && <button type="button" disabled={busy}
              onClick={()=>void load({action:"run"})}>立即运行一次</button>}
          </div>}
      </>}
      {(busy || message) && <p role="status">{busy ? "正在核对例程…" : message}</p>}
      <button className="member-link" type="button" disabled={busy} onClick={()=>void load()}>刷新例程</button>
      {kind==="lead" && fresh && item?.current && <>
        <h3>当前负责 · {item.current.length} 个话题</h3>
        {!!item.current.length && <>
          <small>需核对或决定的话题排在前面，可回到各项最近一轮。</small>
          <ol>{(all ? item.current : item.current.slice(0,3)).map(({line,link})=>
            <li key={link.room}><bdi>{line}</bdi>{m && <Sources m={m} link={link}/>}</li>)}</ol>
          {item.current.length>3 && <button className="member-link" type="button" onClick={()=>reveal(!all)}>
            {all ? "收起话题" : "查看全部 "+item.current.length+" 个话题"}
          </button>}
        </>}
      </>}
      {!!item?.history.length && <>
        <h3>{kind==="lead" ? "运行历史 · 仅反映当时情况" : "运行结果"}</h3>
        {item.history.map((run,i)=><details className="member-event" key={kind+run.at+"-"+i} open={kind!=="lead" && !i}>
          <summary>{stamp(run.at)}　{run.due ? "定时" : "手动"}运行</summary>
          {run.due && <small>计划时间 {stamp(run.due)}{run.skipped>0 && "，跳过了之前的 "+run.skipped+" 期"}</small>}
          <p>{run.total ? "共 "+run.total+" 条"+(run.total>10 ? "，列出前十条。" : "。") : "没有符合条件的记录。"}</p>
          {!!run.lines.length && <ol>{run.lines.map((line,n)=><li key={n}><bdi>{line}</bdi>
            {m && run.links && <Sources m={m} link={run.links[n]}/>}</li>)}</ol>}
        </details>)}
      </>}
    </>}
  </section>;
}

/** One bounded overview. It never starts a routine or calls a model. */
export function RoutineIndex({m,initial=false}:{m:MuseV9Model;initial?:boolean}) {
  const [open,expand]=useState(initial);
  const [rows,show]=useState<Array<{actor:string;kind:Kind;active:boolean;schedule:Schedule;next:number|null;last:{at:number;due:number|null;total:number}|null}>>();
  const [selected,select]=useState("");
  const [error,warn]=useState("");
  const [unavailable,fail]=useState(false);
  const generation=useRef(0);
  const client=m.members;
  async function load() {
    if (!client) return;
    const ticket=++generation.current;
    show(undefined);warn("");
    try {
      const data=await client.rooms.readTool("routines",{op:"overview"}) as {version:number;actionAllowed:boolean;unavailable:boolean;rows:typeof rows};
      if (ticket!==generation.current) return;
      if (data.version!==1 || data.actionAllowed!==false || typeof data.unavailable!=="boolean" || !Array.isArray(data.rows) ||
          !data.rows.every(r=>typeof r.actor==="string" && kinds.includes(r.kind) && typeof r.active==="boolean" &&
            (r.schedule?.type==="interval" && Number.isSafeInteger(r.schedule.hours) && r.schedule.hours>0 && r.schedule.hours<=168 ||
             (r.schedule?.type==="daily" || r.schedule?.type==="weekly" && Number.isSafeInteger(r.schedule.day) && r.schedule.day>=1 && r.schedule.day<=7) && /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(r.schedule.time)) && (r.next===null || Number.isSafeInteger(r.next)) && (!r.last || Number.isSafeInteger(r.last.at) && Number.isSafeInteger(r.last.total)))) throw Error();
      fail(data.unavailable);show(data.rows);
    } catch {if (ticket===generation.current) warn("暂时无法核对例程，请刷新。");}
  }
  useLayoutEffect(()=>{ show(undefined); select(""); warn(""); fail(false); },[client]);
  // Closing or switching workspace invalidates in-flight reads.
  useEffect(()=>{
    if (open && client) void load();
    return ()=>{generation.current++;};
  },[open,client]);
  if (!m.personalSpace || !m.org.enabled || !client) return null;
  return <details open={open} onToggle={e=>{if(e.target===e.currentTarget) expand(e.currentTarget.open);}}>
    <summary>定时例程总览</summary>
    {open && <>
      <p>仅在本机个人空间服务运行时执行。例程不调用模型。</p>
      {error && <p role="alert">{error}</p>}
      {unavailable && <p role="alert">定时服务暂不可用，请刷新核对。</p>}
      {!rows && !error && <p>正在读取例程…</p>}
      {rows?.length===0 && <p>还没有已配置的例程，可选择成员设置。</p>}
      {rows?.map(row=><p key={row.actor+row.kind}>
        <bdi>{m.org.bots.find(b=>b.id===row.actor)?.name ?? "成员待核对"}</bdi> · {titles[row.kind]} · {cadence(row.schedule)} ·
        {!row.active ? "成员已停用" : row.next===null ? "已暂停" : unavailable ? "计划待核对" : "下次 "+stamp(row.next)}
        {row.last && <> · 上次 {stamp(row.last.at)}，{row.last.total} 条</>}
      </p>)}
      <button type="button" onClick={()=>void load()}>刷新例程总览</button>
      <label>按成员查看例程 <select value={selected} onChange={e=>select(e.target.value)}>
        <option value="">请选择成员</option>{m.org.bots.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}
      </select></label>
      {selected && <MemberRoutines key={selected} id={selected} client={client} m={m} onChanged={()=>void load()}/>}
    </>}
  </details>;
}
