import { useEffect, useRef, useState } from "react";
import type { Member } from "./membersClient";
import {BotMark} from "./BotMark";
import "./styles/roomActivity.css";
import { FundingView } from "./FundingView.tsx";
import type {SnapshotControls} from "./SnapshotFiles";
import { SourceWatch } from "./SourceWatch.tsx";

type Props = {
  section?:string;
  timeline?:React.ReactNode;
  picker?:SnapshotControls;
  funding?:(body?:unknown)=>Promise<unknown>;
  sources?:(body?:unknown)=>Promise<unknown>;
  request:(body?:unknown)=>Promise<unknown>; bots:Member[]; actor?:string;
  back:()=>void; jump:(room:string,turn:number)=>void;
};
const states = {queued:"排队中", running:"回复中", unknown:"结果待核", cancelled:"已取消", answered:"已回复"};
type Count = {prompt:number|null; completion:number|null; elapsedMs:number|null};
type Job = Count & {name:string; model:string; state:keyof typeof states};
type Row = {room:string; turn:number; at:number; topic:string|null; direct:string|null;
  kind:string; mode:string; excerpt:string|null; jobs:Job[]};
type Summary = Count & Record<keyof typeof states,number> & {turns:number; notes:number; lookups:number; measured:number};
type Contribution = Omit<Summary,"turns"|"notes"|"lookups"> & {
  actor:string; name:string; assigned:number; named:number; useful:number; check:number;
};
type Page = {contributions?:Contribution[]; version:number; actionAllowed:boolean; rows:Row[]; summary:Summary; next:number|null};
type Filter = {contributions?:boolean; date:string; actor:string; room:string};
const initial:Filter = {date:"", actor:"", room:""};
const origin = "按发起时间统计本机对话与研讨。用量取自回复记录，不含工程交付或费用。";
const pad = (n:number) => String(n).padStart(2,"0");
const day = (d:Date) => d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate());
const time = (at:number) => new Date(at).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false});
const clean = (s:string) => s.replace(/\s+/g," ").trim();

function period({date,actor,room}:Filter) {
  const from = date ? new Date(date+"T00:00:00") : new Date();
  from.setHours(0,0,0,0);
  if (!date) from.setDate(from.getDate()-6);
  const to = new Date(from);
  to.setDate(to.getDate()+(date ? 1 : 7));
  return {start:+from,end:+to,...(actor && {actor}),...(room && {room})};
}

function read(raw:unknown, contributions=false):Page {
  const p = raw as Page;
  const counts = ["turns","notes","lookups","measured","answered","queued","running","unknown","cancelled"] as const;
  if (p?.version !== 1 || p.actionAllowed !== false || !p.summary || !Array.isArray(p.rows) ||
    !counts.every(key => Number.isSafeInteger(p.summary[key]) && p.summary[key] >= 0) ||
    p.summary.measured > p.summary.answered || p.rows.length > 40 || p.rows.length > p.summary.turns ||
    !(p.next === null || Number.isSafeInteger(p.next) && p.next > 0 && p.rows.length) ||
    !p.rows.every(r => r && typeof r.room === "string" && Number.isSafeInteger(r.turn) &&
      Number.isSafeInteger(r.at) && Array.isArray(r.jobs) && r.jobs.every(j => j && Object.hasOwn(states,j.state)))) {
    throw new Error("活动记录不完整，请刷新核对。");
  }
  if (contributions && (!Array.isArray(p.contributions) || !p.contributions.every(c =>
    c && typeof c.actor === "string" && typeof c.name === "string" &&
    [c.assigned,c.named,c.measured,c.useful,c.check,c.answered,c.unknown,c.cancelled,c.running,c.queued]
      .every(n => Number.isSafeInteger(n) && n >= 0) && c.measured <= c.answered &&
    c.useful+c.check <= c.answered && c.named <= c.assigned &&
    c.assigned === c.answered+c.unknown+c.cancelled+c.running+c.queued)))
    throw new Error("成员贡献记录不完整，请刷新核对。");
  return p;
}

export function elapsedLabel(ms:number) {
  if (ms<1000) return ms+" 毫秒";
  const tenths=Math.round(ms/100);
  const min=Math.floor(tenths/600);
  return (min ? min+" 分 " : "")+(tenths%600)/10+" 秒";
}
function usage(c:Count,exact=false) {
  return c.prompt == null || c.completion == null || c.elapsedMs == null ? "用量待核" :
    "输入 "+c.prompt+"、输出 "+c.completion+" 词元，耗时 "+(exact ? c.elapsedMs+" 毫秒" : elapsedLabel(c.elapsedMs));
}
function overview(s:Summary,exact=false) {
  const parts = [s.turns+" 轮记录"];
  if (s.notes) parts.push("笔记 "+s.notes+" 条");
  if (s.lookups) parts.push("查询 "+s.lookups+" 次");
  if (s.measured) parts.push("已核 "+s.measured+" 次回复，"+usage(s,exact));
  if (s.answered > s.measured) parts.push(s.answered-s.measured+" 次回复用量待核");
  for (const state of ["unknown","running","queued","cancelled"] as const)
    if (s[state]) parts.push(states[state]+" "+s[state]+" 次");
  return parts.join("。")+"。";
}
function title(row:Row, bots:Member[]) {
  const who = row.direct ? bots.find(b => b.id === row.direct)?.name || row.jobs[0]?.name || "单聊" : "";
  return clean([who,row.topic].filter(Boolean).join("　") || "本机记录");
}
function description(row:Row) {
  return row.mode === "note" ? "本机笔记" : row.mode === "lookup" ? "本机查询" :
    row.kind === "swarm" ? "研讨" : row.kind === "group" ? "群聊" : "单聊";
}
function report(rows:Row[], summary:Summary, filters:Filter, bots:Member[]) {
  const lines = ["绽　"+filters.date+" 对话清单",origin,"只列问题短摘，省略笔记正文和成员回复原文。"];
  if (filters.actor) lines.push("分配给"+(bots.find(b => b.id === filters.actor)?.name || "所选成员"));
  if (filters.room && rows.length) lines.push("话题　"+title(rows[0],bots));
  lines.push(overview(summary,true));
  for (const row of rows.slice().reverse()) {
    lines.push("",time(row.at)+"　"+description(row)+"　"+title(row,bots));
    if (row.excerpt) lines.push("　"+clean(row.excerpt));
    for (const job of row.jobs)
      lines.push("　"+job.name+"　"+job.model+"　"+states[job.state]+(job.state === "answered" ? "　"+usage(job,true) : ""));
  }
  const link = document.createElement("a");
  link.download = "绽-对话清单-"+filters.date+".txt";
  link.href = URL.createObjectURL(new Blob([lines.join("\n")],{type:"text/plain;charset=utf-8"}));
  try {link.click();} finally {setTimeout(() => URL.revokeObjectURL(link.href),30000);}
}

export async function memberUsage(actor:string,request:Props["request"]) {
  return read(await request(period({...initial,actor}))).summary;
}

export function RoomActivity({request,bots,back,jump,actor,funding,sources,timeline,picker,section}:Props) {
  const [filters, set] = useState({...initial,actor:actor??""});
  const [returnTo, remember] = useState<Filter>();
  const [page, show] = useState<Page>();
  const [topics, list] = useState(new Map<string,string>());
  const [selected, select] = useState<Row>();
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");
  const stamp = useRef(0);
  const today = day(new Date());

  async function load(next:Filter, mode:"read"|"more"|"download"="read") {
    const id = ++stamp.current;
    wait(true); warn("");
    if (mode === "read") {set(next); show(undefined); select(undefined);}
    const range = period(next);
    try {
      let before = mode === "more" ? page?.next : null;
      const rows = mode === "more" && page ? [...page.rows] : [];
      let first = mode === "more" ? page?.summary : undefined;
      do {
        const contributions = next.contributions && mode === "read";
        const data = read(await request({...range,...(before && {before}),...(contributions && {contributions})}),contributions);
        if (id !== stamp.current) return;
        if ((before && data.next && before <= data.next) ||
            (first && JSON.stringify(first) !== JSON.stringify(data.summary)))
          throw new Error("记录有更新，请刷新后再查看。");
        first = data.summary;
        rows.push(...data.rows);
        before = data.next;
        if (mode !== "download") {
          const choices = new Map(next.room || mode === "more" || (next.date === filters.date && next.actor === filters.actor) ? topics : []);
          rows.forEach(r => choices.set(r.room,title(r,bots)));
          list(choices); show({...data,rows}); return;
        }
      } while (before);
      if (rows.length !== first.turns) throw new Error("记录有更新，请重新下载。");
      report(rows,first,next,bots);
    } catch (e) {
      if (id === stamp.current) warn(e instanceof Error && /[一-龥]/.test(e.message) ?
        e.message : "暂时无法读取，请刷新核对。");
    } finally {if (id === stamp.current) wait(false);}
  }

  useEffect(() => {
    void load(filters);
    return () => {stamp.current++;};
  }, []);

  const go = (row:Row) => jump(row.room,row.turn);
  return <section className="room-paper room-activity" aria-label="活动与用量">
    <div className="ra-scroll">
      <h3>活动与用量</h3>
      {timeline}
      {funding && !actor && <FundingView read={funding} picker={picker} bots={bots} initial={section==="funding"}
        activity={!busy && !error && page && filters.actor ? {
          actor:filters.actor,date:filters.date,topic:!!filters.room,summary:page.summary,
        } : undefined}/>}
      {sources && !actor && <SourceWatch read={sources} show="search" initial={section==="search"}/>}
      <div className="ra-filters">
        <button type="button" aria-pressed={!filters.date} disabled={busy}
          onClick={() => void load({...filters,date:"",room:""})}>近七天</button>
        <input type="date" aria-label="活动日期" disabled={busy} value={filters.date} max={today}
          onChange={e => void load({...filters,date:e.target.value,room:""})}/>
        <select aria-label="筛选成员" disabled={busy} value={filters.actor}
          onChange={e => void load({...filters,actor:e.target.value,room:""})}>
          <option value="">全部成员</option>
          {filters.actor && !bots.some(b => b.id === filters.actor) &&
            <option value={filters.actor}>{page?.rows[0]?.jobs[0]?.name || "所选成员"}</option>}
          {bots.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}
        </select>
        <select aria-label="筛选话题" disabled={busy} value={filters.room}
          onChange={e => void load({...filters,room:e.target.value})}>
          <option value="">全部话题</option>
          {Array.from(topics,([id,name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </div>
      <button type="button" className="org-link" disabled={busy} onClick={() => {
        remember(undefined);
        void load(returnTo ?? {...filters,contributions:!filters.contributions});
      }}>{returnTo ? "返回成员贡献" : filters.contributions ? "查看活动记录" : "成员贡献"}</button>
      {filters.contributions ? <>
        <p className="org-hint">「有帮助」「待核实」来自你的标记，不代表独立审核。</p>
        {page?.contributions?.length === 0 && <p className="ra-summary">这段时间没有分配给成员的回复。</p>}
        {page?.contributions?.map(c =>
          <button type="button" className="ra-member" key={c.actor} disabled={busy}
            onClick={() => {remember(filters); void load({...filters,actor:c.actor,contributions:false});}}>
            <BotMark person={bots.find(b=>b.id===c.actor)} chief={c.actor===bots[0]?.id} size={34}/>
            <span><strong>{c.name}</strong>　已答 {c.answered} / {c.assigned} 次
            <small>单独提问或点名 {c.named} 次
              {c.unknown>0 && " · 结果待核 "+c.unknown}{c.cancelled>0 && " · 已取消 "+c.cancelled}
              {c.queued > 0 && " · 排队中 "+c.queued}{c.running > 0 && " · 回复中 "+c.running}</small>
            {c.useful+c.check>0 && <small>有帮助 {c.useful} · 待核实 {c.check}</small>}
            {c.measured > 0 && <small>{c.measured} 次回复 · {usage(c)}</small>}
            {c.answered > c.measured && <small>{c.answered-c.measured} 次回复用量待核</small>}</span>
          </button>)}
      </> : <>
      <details className="v9-fold"><summary>统计范围</summary><p className="org-hint">{origin}{filters.actor && "仅统计分配给该成员的回复。"}</p></details>
      {page && <p className="ra-summary">{page.summary.turns ? overview(page.summary) : "这段时间没有符合条件的记录。"}</p>}
      {page?.rows.map((row,i,rows) => {
        const date = day(new Date(row.at));
        return <div key={row.room+":"+row.turn}>
          {(!i || date !== day(new Date(rows[i-1].at))) && <h4>{date}</h4>}
          <button type="button" className="ra-row" aria-pressed={row===selected} disabled={busy}
            onClick={() => select(row === selected ? undefined : row)} onDoubleClick={() => go(row)}
            onKeyDown={e => {if (e.key === "Enter") {e.preventDefault();go(row);}}}>
            {row.excerpt || "本机笔记"}
          </button>
          {row===selected && <p className="org-hint">{time(row.at)}　{title(row,bots)}　{row.jobs.length ?
            row.jobs.map(j => j.name+states[j.state]).join("、") : description(row)}</p>}
        </div>;
      })}
      {page?.next && <button type="button" className="org-link" disabled={busy}
        onClick={() => void load(filters,"more")}>更早记录</button>}
      </>}
    </div>
    {(busy || error) && <p role={error ? "alert" : "status"} className="org-hint">{error || "正在核对活动…"}</p>}
    <div className="room-actions">
      <button type="button" onClick={() => {
        if (!returnTo) return back();
        remember(undefined); void load(returnTo);
      }}>返回</button>
      <button type="button" disabled={busy} onClick={() => void load(filters)}>刷新</button>
      {selected ? <button type="button" className="btn-primary" disabled={busy}
        onClick={() => go(selected)}>回到消息</button> :
        <button type="button" className="btn-primary" disabled={busy || !page}
          onClick={() => void load({...filters,date:filters.date || today},"download")}>
          {filters.date ? "下载日清单" : "下载今日清单"}</button>}
    </div>
  </section>;
}
