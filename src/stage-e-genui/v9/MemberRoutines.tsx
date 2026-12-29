import {useRef, useState} from "react";
import {ConversationError} from "./conversationClient";
import type {MembersClient} from "./membersClient";
import {kinds, routines, titles, type Change, type Kind, type Routines, type Schedule} from "./memberRoutines";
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

export function MemberRoutines({id,client}:{id:string;client:MembersClient}) {
  const [open,expand] = useState(false);
  const [kind,choose] = useState<Kind>("todos");
  const [view,show] = useState<Routines>();
  const [editing,edit] = useState(false);
  const [busy,wait] = useState(false);
  const [message,tell] = useState("");
  const pending = useRef(false);
  const item = view?.items[kind];
  async function load(change?:Change) {
    if (pending.current) return;
    pending.current = true;
    wait(true); tell("");
    try {
      const next = await routines(client,id,change && item ? {...change,kind,stamp:item.stamp} : undefined);
      show(next);
      if (change) {
        edit(false);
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
        <select aria-label="例程内容" disabled={busy||editing} value={kind} onChange={e=>{choose(e.target.value as Kind);tell("");}}>
          {kinds.map(k=><option key={k} value={k}>{titles[k]}</option>)}
        </select>
        <small>{kind==="todos" ? "包括归档话题中分配给这位成员的待办。" :
          kind==="review" ? "列出标记待核实、结果待核或取消的回复。" : "列出当前负责人是这位成员的未归档群聊和研讨。"}</small>
        <small>每项保留最近十次结果，每次最多列十条。</small>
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
      {!!item?.history.length && <>
        <h3>运行结果</h3>
        {item.history.map((run,i)=><details className="member-event" key={kind+run.at+"-"+i} open={!i}>
          <summary>{stamp(run.at)}　{run.due ? "定时" : "手动"}运行</summary>
          {run.due && <small>计划时间 {stamp(run.due)}{run.skipped>0 && "，跳过了之前的 "+run.skipped+" 期"}</small>}
          <p>{run.total ? "共 "+run.total+" 条"+(run.total>10 ? "，列出最近十条。" : "。") : "没有符合条件的记录。"}</p>
          {!!run.lines.length && <ol>{run.lines.map((line,n)=><li key={n}>{line}</li>)}</ol>}
        </details>)}
      </>}
    </>}
  </section>;
}
