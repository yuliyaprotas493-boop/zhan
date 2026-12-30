import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { auditKinds, auditQuery, readAudit, sourceTypes, type AuditRow, type Cursor, type Filters } from "./memberAudit.ts";
import "./styles/member-audit.css";

type Props={m:MuseV9Model;actor?:string;initial?:boolean};
const day=(at:number)=>new Date(at).toLocaleDateString("zh-CN");
const time=(at:number)=>new Date(at).toLocaleTimeString("zh-CN",{hour12:false});

function EventLine({m,row}:{m:MuseV9Model;row:AuditRow}) {
  const o=m.org;
  const person=o.bots.find(p=>p.id===row.actor);
  const name=(id:string)=>o.bots.find(p=>p.id===id)?.name || "原成员";
  const room=o.rooms.find(r=>r.id===row.room);
  function viewRoom() {
    if (!room) return;
    if (row.turn) {
      if (o.jump(room.id,row.turn)) m.forceBookPage(1);
      return;
    }
    o.select(room);
    o.setTool(undefined);
    m.forceBookPage(2);
  }
  return <details className="ma-event">
    <summary>
      <time dateTime={new Date(row.at).toISOString()}>{time(row.at)}</time>
      <span>{row.title}{row.actor && <>　<bdi>{name(row.actor)}</bdi></>}</span>
    </summary>
    <div>
      <p>{row.by==="owner"?"我":"本机"}　{sourceTypes[row.source]}。{row.detail}</p>
      {(row.actor || !!row.others.length) && <p>{row.others.length>0 &&
        <>来源成员　<bdi>{row.others.map(name).join("、")}</bdi>　</>}
        {row.actor && <>关联成员　<bdi>{name(row.actor)}</bdi></>}</p>}
      {row.source==="snapshot" && <p>只保留近期运行结果，较早的快照可能已移出清单。</p>}
      {row.kind==="approval" && <p>可在「待我定」核对本机插件回执。</p>}
      {row.kind==="inspection" && o.current && <button type="button" onClick={()=>{
        o.setTool({name:"device",section:"health",room:o.current!.id});
      }}>查看数据新鲜度</button>}
      {room && <button type="button" onClick={viewRoom}>{row.turn?"回到第 "+row.turn+" 轮":"查看话题脉络"}</button>}
      {person && row.kind==="memory" && !row.room && <button type="button" onClick={()=>{
        m.setFromBook(true);m.setMemberFocus(person.id);m.setMode("drawer");
      }}>查看成员档案与版本</button>}
      {row.topic && m.discussions && <button type="button" onClick={()=>{
        o.setTool(undefined);m.setSpace("decisions");
        m.setSheetTarget({kind:"discussion",id:row.topic!});m.setMode("sheet");
      }}>查看选择与经验</button>}
    </div>
  </details>;
}

function Timeline({m,actor}:Props) {
  const o=m.org, read=useRef(o.audit);
  read.current=o.audit;
  const [filters,set]=useState<Filters>({actor:actor??"",date:"",kind:""});
  const [stack,pages]=useState<Cursor[]>([]);
  const [revision,refresh]=useState(0);
  const [result,show]=useState<ReturnType<typeof readAudit>>();
  const [failed,fail]=useState(false);
  const before=stack.at(-1);
  useEffect(()=>{
    let open=true;
    fail(false);
    show(undefined);
    void (async ()=>{
      const query=auditQuery(filters,before);
      const page=readAudit(await read.current(query),query);
      if (open) show(page);
    })().catch(()=>{if(open)fail(true);});
    return ()=>{open=false;};
  },[filters,before,revision]);
  function change(fields:Partial<Filters>) {
    show(undefined);pages([]);set(old=>({...old,...fields}));
  }
  return <div className="ma-body">
    <div className="ra-filters">
      <select aria-label="审计类型" value={filters.kind} onChange={e=>change({kind:e.target.value as Filters["kind"]})}>
        <option value="">全部事件</option>
        {Object.entries(auditKinds).map(([k,v])=><option value={k} key={k}>{v}</option>)}
      </select>
      <select aria-label="审计成员" value={filters.actor} onChange={e=>change({actor:e.target.value})}>
        <option value="">全部成员与全局</option>
        {filters.actor && !o.bots.some(b=>b.id===filters.actor) && <option value={filters.actor}>所选成员</option>}
        {o.bots.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      <input type="date" aria-label="审计日期" min="1970-01-01" value={filters.date}
        onChange={e=>change({date:e.target.value})}/>
      <button type="button" onClick={()=>{pages([]);refresh(n=>n+1);}}>刷新记录</button>
    </div>
    {filters.date && <button type="button" onClick={()=>change({date:""})}>全部日期</button>}
    <p>按本机时间从新到旧。只列动作与出处，正文留在原处。</p>
    {filters.actor && <p>只列与这位成员有关的记录。查看授权、插件审批、旧频道决定和巡检，请选「全部成员与全局」。</p>}
    {filters.kind==="authorization" && <p>仅列开始留存后作出的授权决定，不代表已运行模型。</p>}
    {filters.kind==="approval" && !filters.actor && result && <p>{result.inbox
      ? "按收件箱现存记录列出申请、拒绝决定和匹配的插件回执。写入拒绝后仍需核对回执。"
      : "本次工作台未接入本机审批收件箱。"}</p>}
    {filters.kind==="inspection" && !filters.actor && <p>仅列本机核对数据新鲜度时发现的变化，最近 80 条。切换来源或重启后清空。</p>}
    {filters.kind==="routine" && <p>设置变更从开始留存时起列出。运行结果是滚动快照。</p>}
    {filters.kind==="channel" && !filters.actor && result && !result.legacy &&
      <p>尚未核对旧频道来源，只可查看当前已接入来源的本机决定。</p>}
    {failed ? <p role="alert">暂时无法核对记录，请刷新后再试。</p> : !result ? <p role="status">正在核对本机记录…</p> :
      <>
        {result.partial && <p role="alert">部分来源未能完整读取或核对，只显示可确认的记录。</p>}
        {!result.rows.length && <p>当前范围没有可显示的记录。</p>}
        {result.rows.map((row,i,all)=><div key={row.cursor.join("/")}>
          {(!i || day(row.at)!==day(all[i-1].at)) && <h4>{day(row.at)}</h4>}
          <EventLine m={m} row={row}/>
        </div>)}
        <div className="ma-nav">
          {!!stack.length && <button type="button" onClick={()=>pages(old=>old.slice(0,-1))}>较新的记录</button>}
          {result.next && <button type="button" onClick={()=>pages(old=>[...old,result.next!])}>更早的记录</button>}
        </div>
      </>}
  </div>;
}

export function MemberAudit(props:Props) {
  const [open,expand]=useState(!!props.initial);
  if (!props.m.personalSpace || !props.m.org.enabled) return null;
  return <details open={open} className="member-audit" onToggle={e=>{if(e.target===e.currentTarget) expand(e.currentTarget.open);}}>
    <summary>事件流与记忆审计</summary>
    {open && <Timeline {...props} key={props.actor}/>}
  </details>;
}
