import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  changes, checkEstimate, comparison, elapsed, eventSummary, failureHints, levels,
  lineNames, lineStates, parseWatch, searchLabels, stateLabels, timeLabel,
  type Search, type SnapshotRow, type Watch,
} from "./sourceWatch.ts";
import "./styles/source-watch.css";

type Connected = Extract<Watch,{connected:true}>;
type Props = {read:(body?:unknown)=>Promise<unknown>; show:"search"|"health"; initial?:boolean; revision?:number};
type Action = {op:"start";scope:string}|{op:"stop"|"refresh"};

function More<T>({items,render}:{items:T[];render:(value:T,i:number)=>ReactNode}) {
  const [amount,more] = useState(8);
  return <>
    <ul>{items.slice(0,amount).map((item,i)=><li key={i}>{render(item,i)}</li>)}</ul>
    {amount<items.length && <button type="button" onClick={()=>more(amount+16)}>查看更多</button>}
  </>;
}

function Line({title,status,children}:{title:string;status:string;children?:ReactNode}) {
  return <>
    <div className="sw-line"><bdi>{title}</bdi><span>{status}</span></div>
    {children && <p>{children}</p>}
  </>;
}

function Source({row,at}:{row:SnapshotRow;at:number}) {
  return <Line title={row.name} status={stateLabels[row.state]}>
    {row.at!==null && <span>{row.key==="loop"?"上次成功　":""}{elapsed(row.at,at)}</span>}
    {row.cycle!==null && row.cycle!==row.at && <span>最近一轮　{timeLabel(row.cycle)}</span>}
    {(row.reason || row.note) && <span>{row.reason}{row.note}</span>}
  </Line>;
}

function SearchSource({s,at}:{s:Search["sources"][number];at:number}) {
  const prior = s.previous;
  const items = comparison(prior?.items,s.items);
  const failures = comparison(prior?.fails,s.fails);
  return <Line title={s.name} status={searchLabels[s.status]}>
    {(s.at!==null || s.status!=="never") && <span>{elapsed(s.at,at)}</span>}
    {prior && <span>前次查验　{timeLabel(prior.at)}，{prior.status==="error"?"失败":prior.status==="ok"?"成功":"没有变化"}</span>}
    {items && <span>记录条目 {items} 条</span>}
    {!!(s.fails || prior?.fails) && <span>失败 {failures} 次</span>}
    {s.reason && <span>{s.reason}</span>}
    {s.status==="error" && <span>{s.cause ? failureHints[s.cause] :
      "快照未提供失败原因。请在采集端核对最近一次报错。"}</span>}
    {s.status==="error" && s.nextCheckAt && (!s.at || s.nextCheckAt>s.at) &&
      <span>采集端原定下次查验　{timeLabel(s.nextCheckAt)}</span>}
  </Line>;
}

function SearchReport({search,at}:{search:Search;at:number}) {
  const {sources,events,truncated,pending} = search;
  return <>
    {!!sources.length && <details open>
      <summary>搜查源　{sources.length}</summary>
      {sources.some(s=>s.previous) &&
        <p>箭头表示工作台本次运行期间读到的同名来源从前次到本次的变化。</p>}
      <More items={sources} render={s=><SearchSource s={s} at={at}/>}/>
    </details>}
    {events.length ? <details open>
      <summary>最近变化　{events.length}</summary>
      <p>{eventSummary(events)}。{truncated && "这里只列最近的部分记录。"}</p>
      <More items={events} render={e=><Line title={e.name || "来源待核对"} status={changes[e.kind]}>
        <span>{e.at===null ? "时间待核对" : timeLabel(e.at)}</span>
        {e.kind==="page_changed" && <span>{e.diffCounts ?
          `差异片段中新增 ${e.diffCounts.added} 行，删除 ${e.diffCounts.removed} 行。` :
          "快照未提供可核对的增删行数。"}</span>}
      </Line>}/>
    </details> : <p>这份快照没有列出变化。</p>}
    {pending!==null && pending>0 && <p>生成快照时有 {pending} 条事件待接收。</p>}
  </>;
}

function Health({data}:{data:Connected}) {
  const missing = data.rows.filter(r=>r.state==="missing");
  const rows = data.rows.filter(r=>r.state!=="missing");
  return <>
    {!!rows.length && <More items={rows} render={r=><Source row={r} at={data.readAt}/>}/>}
    {!!data.lines?.length && <details>
      <summary>旧版线路巡检　{data.lines.length}</summary>
      <p>以下是旧版报告中的状态，与本次工作台的实时推送连接分开记录。本机不会重启或修复线路。</p>
      <More items={data.lines} render={line=><Line title={lineNames[line.key]} status={lineStates[line.status]}>
        {line.note && <span>{line.note}</span>}
        {line.heartbeatAt && <span>上次心跳　{timeLabel(line.heartbeatAt)}</span>}
        {!!line.fails && <span>连续修复失败 {line.fails} 次</span>}
        {line.nextRetryAt && <span>旧版原定重试　{timeLabel(line.nextRetryAt)}</span>}
      </Line>}/>
    </details>}
    {!!data.checks.length && <details>
      <summary>旧版巡检结果　{data.checks.length}</summary>
      <p>保留巡检当时的判断。按原记录未更新推算经过时间，部分记录以文件修改时间计。本机没有重新检查外部服务。</p>
      <More items={data.checks} render={c=><Line title={c.name} status={"巡检时"+levels[c.level]}>
        {c.age!==null && <span>{c.age<0 ? "巡检时记录时间在未来" : "巡检时已过去约 "+c.age+" 秒"}</span>}
        {c.age===null && c.limit!=null && <span>缺少时间记录，无法推算。</span>}
        {c.age!==null && c.age>=0 && <span>{checkEstimate(c) || "未取得有效的巡检时间，无法推算。"}</span>}
      </Line>}/>
    </details>}
    {!!data.history.length && <details>
      <summary>本次服务的状态变化　{data.history.length}</summary>
      <p>记录查看和本机保鲜时发现的变化，保留最近八十条，服务重启后清空。</p>
      <More items={data.history} render={h=><Line title={h.name}
        status={h.after==="current" ? "已恢复" : stateLabels[h.after]}>
        {timeLabel(h.at)}　此前{stateLabels[h.before]}
        {h.reason && <span>{h.reason}</span>}
      </Line>}/>
    </details>}
    {!!missing.length && <details>
      <summary>未提供的记录　{missing.length}</summary>
      <p>所选来源没有提供{missing.map(m=>m.name).join("、")}。</p>
    </details>}
  </>;
}

function Report({view,show,busy,run}:{view:Watch;show:Props["show"];busy:boolean;run:(body:Action)=>void}) {
  if (!view.connected) return <p>尚未接入旧版记录。可在「设备与存储」选择快照文件。</p>;
  if (view.error) return <p role="alert">{view.error}本机保鲜已关闭。</p>;
  const row = view.rows.find(item=>item.key==="search");
  const {active,scope,intervalSec,cycles,failures,lastAt,lastOkAt,recoveredAt}=view.monitor;
  return <>
    <p>本机核对于 {timeLabel(view.readAt)}。{view.selection ?
      "这批快照由你选入，只核对内容和时效。要看新数据，请重新选择文件。" :
      "只读本机快照，不启动上游采集。"}</p>
    {show==="health" ? <>
      {view.watching && scope && <div className="sw-control">
        <button type="button" disabled={busy} onClick={()=>run(active?{op:"stop"}:{op:"start",scope})}>
          {active?"停止本机保鲜":"开启本机保鲜"}
        </button>
        <span>{active?"保鲜中，离开此页仍会核对。":"开启后可离开此页。"}本次工作台运行期间每 {intervalSec} 秒核对一次。</span>
      </div>}
      {lastAt && <p>
        本机保鲜共 {cycles} 轮，最近一轮 {timeLabel(lastAt)}。
        {failures>0 ? <span>连续 {failures} 轮未能完整读取。{lastOkAt && "上次读全于 "+timeLabel(lastOkAt)+"。"}
          {active && "下一轮将重试。"}</span> : recoveredAt && <span>已于 {timeLabel(recoveredAt)} 恢复读取。</span>}
      </p>}
    </> : active && <p>本机保鲜中，可在“数据新鲜度”停止。</p>}
    {show==="health" ? <Health data={view}/> : <>
      {row && <Source row={row} at={view.readAt}/>}
      {view.search && <SearchReport search={view.search} at={view.readAt}/>}
    </>}
  </>;
}

export function SourceWatch({read,show,revision,initial=false}:Props) {
  const [open,expand] = useState(initial);
  const [view,display] = useState<Watch>();
  const [busy,wait] = useState(false);
  const [failed,fail] = useState(false);
  const request = useRef<((body:Action)=>void)|null>(null);
  const reader = useRef(read);
  reader.current=read;
  const title=show==="health"?"数据新鲜度":"实时搜查";
  useEffect(()=>{
    if (!open) return;
    let stopped=false, pending=false, watching=false;
    let timer:ReturnType<typeof setTimeout>|undefined;
    async function sample(body?:Action) {
      if (stopped || pending || document.hidden) return;
      clearTimeout(timer);
      pending=true;
      wait(true);
      try {
        const next=parseWatch(await reader.current(body));
        if (stopped) return;
        watching=next.watching;
        display(next);fail(false);
      } catch {
        if (stopped) return;
        display(undefined);fail(true);
      } finally {
        pending=false;
        if (!stopped) {
          wait(false);
          if (watching && !document.hidden) timer=setTimeout(()=>void sample(),30000);
        }
      }
    }
    function focus() {
      clearTimeout(timer);
      if (!document.hidden) void sample();
    }
    request.current=sample;
    document.addEventListener("visibilitychange",focus);
    void Promise.resolve().then(()=>sample(revision ? {op:"refresh"} : undefined));
    return ()=>{request.current=null;stopped=true;clearTimeout(timer);document.removeEventListener("visibilitychange",focus);};
  },[open,revision]);
  return <section className="source-watch" aria-label={title}>
    <button type="button" className="org-link" aria-expanded={open}
      onClick={()=>{expand(!open);display(undefined);fail(false);}}>{title}</button>
    {open && <>
      {view && <Report view={view} show={show} busy={busy} run={body=>request.current?.(body)}/>}
      {failed && <p role="alert">暂时无法核对，请检查个人空间权限与快照目录。</p>}
      <button type="button" disabled={busy} onClick={()=>request.current?.({op:"refresh"})}>{busy?"正在核对…":"重新核对来源"}</button>
    </>}
  </section>;
}
