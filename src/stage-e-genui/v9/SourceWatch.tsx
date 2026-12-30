import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { observeLine, readLine } from "../workbenchEvents";
import {
  changes, checkEstimate, comparison, elapsed, eventSummary, failureHints, freshnessPath, levels,
  lineNames, lineStates, parseWatch, runningFigures, searchLabels, stateLabels, timeLabel,
  fiveChecks, fiveFiles, parseFive, projectFive, stageNames, type FiveReport, type Stage,
  type Search, type SnapshotRow, type Watch,
} from "./sourceWatch.ts";
import "./styles/source-watch.css";

type Connected = Extract<Watch,{connected:true}>;
type Props = {read:(body?:unknown)=>Promise<unknown>; show:"search"|"health"; initial?:boolean; revision?:number};
type Action = {op:"start"|"status";scope:string}|{op:"stop"|"refresh"};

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

function PushStatus({data}:{data:Connected}) {
  const current=useSyncExternalStore(observeLine,readLine);
  const live=current.state==="streaming" ? (current.interruptions ? "已恢复连接" : "已连接") :
    ({waiting:"等待连接",retrying:"断线重连中",stopped:"已停止"})[current.state];
  const report=data.rows.find(r=>r.key==="watchdog");
  const sse=data.lines?.find(line=>line.key==="sse");
  return <p className="sw-push" role="status">
    工作台推送{live}。{current.interruptions>0 && "本次中断 "+current.interruptions+" 次。"}
    {sse ? <span>旧版推送线路在巡检时{lineStates[sse.status]}。{sse.note && sse.note+"。"}
      {report && report.state!=="current" && "报告状态为「"+stateLabels[report.state]+"」。"}</span> :
      <span>旧版报告未列出推送线路。</span>}
  </p>;
}

function Health({data}:{data:Connected}) {
  const missing = data.rows.filter(r=>r.state==="missing");
  const rows = data.rows.filter(r=>r.state!=="missing");
  const {path,rest}=freshnessPath(data.checks);
  const {figures,difference}=runningFigures(rows);
  const alerts=path.filter(r=>r.status!=="推算未超限");
  return <>
    {rows.some(r=>r.key==="watchdog") && <PushStatus data={data}/>}
    {!!path.length && <p className="sw-path" role="status">会话到发布的五段时效　
      {alerts.length ? alerts.map(r=>r.name+" "+r.status).join("、") : "按原报告推算均未超限"}</p>}
    {!!figures.length && <details>
      <summary>运行数核对　{difference}</summary>
      <p>各项取自不同时间的旧版记录，不能相加。会话包含外部会话，在岗数只认登记心跳。</p>
      <ol aria-label="各来源运行数">{figures.map(({row,parts})=><li key={row.key}>
        <Line title={row.key==="probe" ? "巡检报告" : row.name} status={stateLabels[row.state]}>
          <span>{row.at===null ? "未提供采集时间" : timeLabel(row.at)}</span>
          {parts.map((part,i)=><span key={i}>{part}</span>)}
          {row.key==="queue" ? <span>按所列消息计数。已送到仍等回复的消息只计入在跑。</span> :
            row.key==="sessions" ? <span>按所列会话计数，只有活动的会话不计入在跑。</span> :
            <span>同刻指会话采集时。巡检时的登记可能已变化，活动条数不计入人数。</span>}
        </Line>
      </li>)}</ol>
    </details>}
    {!!rows.length && <More items={rows} render={r=><Source row={r} at={data.readAt}/>}/>}
    {!!data.lines?.length && <details>
      <summary>旧版线路巡检明细　{data.lines.length}</summary>
      <p>以下是旧版报告中的状态，与本次工作台的实时推送连接分开记录。本机不会重启或修复线路。</p>
      <More items={data.lines} render={line=><Line title={lineNames[line.key]} status={lineStates[line.status]}>
        {line.note && <span>{line.note}</span>}
        {line.heartbeatAt && <span>上次心跳　{timeLabel(line.heartbeatAt)}</span>}
        {!!line.fails && <span>连续修复失败 {line.fails} 次</span>}
        {line.nextRetryAt && <span>旧版原定重试　{timeLabel(line.nextRetryAt)}</span>}
      </Line>}/>
    </details>}
    {!!data.checks.length && <details>
      <summary>数据时效与一致性检查明细　{data.checks.length}</summary>
      <p>保留巡检当时的判断。按原记录未更新推算经过时间，部分记录以文件修改时间计。本机没有重新检查外部服务。</p>
      {!!path.length && <ol aria-label="会话到发布的五段时效">
        {path.map(r=><li key={r.name}><Line title={r.name} status={r.status}>
          {r.check && <span>巡检时{levels[r.check.level]}。{checkEstimate(r.check)}</span>}
          {r.issue && <span>{r.issue.name}在巡检时有{levels[r.issue.level]}。</span>}
        </Line></li>)}
      </ol>}
      {!!rest.length && <More items={rest} render={c=><Line title={c.name} status={"巡检时"+levels[c.level]}>
        {c.age!==null && <span>{c.age<0 ? "巡检时记录时间在未来" : "巡检时已过去约 "+c.age+" 秒"}</span>}
        {c.age===null && c.limit!=null && <span>缺少时间记录，无法推算。</span>}
        {c.age!==null && c.age>=0 && <span>{checkEstimate(c) || "未取得有效的巡检时间，无法推算。"}</span>}
      </Line>}/>}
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
  const row = view.rows.find(item=>item.key==="search");
  const {active,scope,intervalSec,cycles,failures,lastAt,lastOkAt,recoveredAt}=view.monitor;
  if (view.error && !active) return <p role="alert">{view.error}本机保鲜已关闭。</p>;
  return <>
    {view.error ? <p role="status">{view.error}本机保鲜会等待原目录恢复。目录更换或权限异常时停止。</p> :
    <p>本机核对于 {timeLabel(view.readAt)}。{view.selection ?
      "这批快照由你选入，只核对内容和时效。要看新数据，请重新选择文件。" :
      "只读本机快照，不启动上游采集。"}</p>}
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
    {!view.error && (show==="health" ? <Health data={view}/> : <>
      {row && <Source row={row} at={view.readAt}/>}
      {view.search && <SearchReport search={view.search} at={view.readAt}/>}
    </>)}
  </>;
}

function downloadFive(report:FiveReport) {
  const link=document.createElement("a");
  link.download="freshness-live.json";
  link.href=URL.createObjectURL(new Blob([JSON.stringify(report)],{type:"application/json"}));
  try {link.click();}
  finally {setTimeout(()=>URL.revokeObjectURL(link.href),30000);}
}

function FiveResults({report:r}:{report:FiveReport}) {
  const {running:n}=r;
  return <div role="region" aria-label="本次快照核对">
    <p>核对于 {timeLabel(Date.parse(r.at))}，以当时为准。生成超过 {r.maxAgeSec} 秒或超前超过 5 秒视为异常。</p>
    <ol>{r.checks.filter(c=>Object.hasOwn(fiveFiles,c.name)).map(c=>
      <li key={c.name}><Line title={fiveChecks[c.name]} status={c.ageSec===undefined ? "缺少生成时间" :
        (c.ageSec<0 ? "超前 "+(-c.ageSec) : "已过 "+c.ageSec)+" 秒 · "+levels[c.level]}/></li>)}</ol>
    <p>在跑人数　会话 {n.sessions??"未知"} · 动态 {n.feed??"未知"} · 总览 {n.snapshot??"未知"}</p>
    {r.checks.filter(c=>!Object.hasOwn(fiveFiles,c.name) && c.level!=="ok").map(c=>
      <p key={c.name}>{fiveChecks[c.name]}{c.name==="writerUnverified" || c.name==="runningUnknown" ? "。" :
        " · "+levels[c.level]+"。"}{c.name==="runningConsistency" && (c.level==="alarm" ?
          "同轮人数不一致，请检查采集记录。" : "人数不一致，请用同一轮记录复核。")}
        {c.name==="mirrorConsistency" && "与原件生成时间相差超过 35 秒。"}
        {c.name==="sessionsFormat" && "缺少有效的活动或未核实人数。"}
      </p>)}
    <button type="button" onClick={()=>downloadFive(r)}>下载检查报告</button>
    <p>报告只含时间、人数和检查结果。可在「设备与存储」选入 freshness-live.json 查看。</p>
  </div>;
}

function StageFile({stage,selected,choose}:{stage:Stage;selected:boolean;choose:(stage:Stage,input:HTMLInputElement)=>void}) {
  const picker=useRef<HTMLInputElement>(null);
  const [title,folder,name]=fiveFiles[stage];
  return <div className="sw-control">
    <span>{title} · {folder}<br/>{name}</span>
    <input ref={picker} type="file" hidden accept=".json" onChange={e=>choose(stage,e.currentTarget)}/>
    <button type="button" aria-label={(selected?"重选":"选择")+title} onClick={()=>picker.current?.click()}>
      {selected?"已选 · 重选":"选择"}
    </button>
  </div>;
}

function FiveInputs({read}:Pick<Props,"read">) {
  const [files,select]=useState<Partial<Record<Stage,File>>>({});
  const [result,display]=useState<FiveReport>();
  const [fault,warn]=useState("");
  const [pending,wait]=useState(false);
  const ticket=useRef(0);
  useEffect(()=>()=>{ticket.current++;},[]);
  function choose(stage:Stage,input:HTMLInputElement) {
    ticket.current++;display(undefined);wait(false);
    const file=input.files?.[0];
    const ok=file && file.name===fiveFiles[stage][2] && file.size>0 && file.size<=4*1024*1024;
    warn(file && !ok ? "请按所示名称选择不超过 4 MiB 的非空文件。" : "");
    select(prev=>({...prev,[stage]:ok?file:undefined}));
    if (!ok) input.value="";
  }
  async function measure() {
    const request=++ticket.current;
    wait(true);display(undefined);warn("");
    try {
      const samples:Partial<Record<Stage,unknown>>={};
      for (const stage of stageNames) {
        const data=await files[stage]!.arrayBuffer();
        if (request!==ticket.current) return;
        if (data.byteLength!==files[stage]!.size) throw Error();
        samples[stage]=projectFive(stage,new TextDecoder("utf-8",{fatal:true}).decode(data));
      }
      const reply=parseFive(await read({op:"probe",samples}));
      if (request===ticket.current) display(reply);
    } catch {
      if (request===ticket.current) warn("无法完成核对，请检查个人空间权限并重新选择五份有效的 JSON 快照。");
    } finally {
      if (request===ticket.current) wait(false);
    }
  }
  return <>
    <p>逐份选择本人有权读取的旧版文件，每份最多 4 MiB。浏览器无法核实目录，请区分同名原件和副本。</p>
    <p>点击后只把生成时间与人数交给本机工作台，不接入目录。收起即清除所选文件和本次结果。</p>
    {stageNames.map(stage=><StageFile key={stage} stage={stage} selected={!!files[stage]} choose={choose}/>)}
    {fault && <p role="alert">{fault}</p>}
    <button type="button" disabled={pending || stageNames.some(k=>!files[k])} onClick={()=>void measure()}>
      {pending?"核对中…":"开始本次核对"}
    </button>
    {result && <FiveResults report={result}/>}
    <details><summary>也可用随包工具核对目录</summary>
      <p>本人私有目录可用 python3 -IB tools/zhan_freshness_probe.py --help 查看参数。只读上列五份文件，不扫描进程，不覆盖报告。</p>
    </details>
  </>;
}

function FiveProbe({read}:Pick<Props,"read">) {
  const [open,expand]=useState(false);
  return <details onToggle={e=>expand(e.currentTarget.open)}>
    <summary>核对五份快照</summary>
    {open && <FiveInputs read={read}/>}
  </details>;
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
    let stopped=false, pending=false, watching=false, retries=0;
    let observe:Action|undefined;
    let timer:ReturnType<typeof setTimeout>|undefined;
    async function sample(body?:Action) {
      if (stopped || pending || document.hidden) return;
      clearTimeout(timer);
      pending=true;
      wait(true);
      try {
        const next=parseWatch(await reader.current(body));
        if (stopped) return;
        watching=next.watching && (!next.connected || !next.error || next.monitor.active);
        observe=next.connected && next.monitor.active && next.monitor.scope ?
          {op:"status",scope:next.monitor.scope} : undefined;
        retries=0;
        display(next);fail(false);
      } catch {
        if (stopped) return;
        ++retries;
        display(undefined);fail(true);
      } finally {
        pending=false;
        if (!stopped) {
          wait(false);
          // Retry a read only. Never replay an uncertain start or stop.
          if (!document.hidden && (retries ? retries<=2 : watching))
            timer=setTimeout(()=>void sample(observe),retries ? 5000 : observe ? 31000 : 30000);
        }
      }
    }
    function focus() {
      clearTimeout(timer);
      if (!document.hidden) void sample(observe);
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
      {show==="health" && view && (!view.connected || !view.error) &&
        <FiveProbe key={String(revision)+(view.connected ? view.monitor.scope : "")} read={read}/>}
      {failed && <p role="alert">暂时无法核对，请检查个人空间权限与快照目录。</p>}
      <button type="button" disabled={busy} onClick={()=>request.current?.({op:"refresh"})}>{busy?"正在核对…":"重新核对来源"}</button>
    </>}
  </section>;
}
