import {useEffect,useRef,useState} from "react";
import type {MembersClient} from "./membersClient";
import {copyBody,CopyError,copyName,phases} from "./orcaEvidence.ts";
import {laneCounts,lanes,laneStates,readLanes,type Action,type Lane,type Row,type View} from "./orca_lanes.ts";
import "./styles/orca-lanes.css";

const when=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});

function Receipt({row}:{row:Row}) {
  const [limit,more]=useState(12);
  const report=row.report;
  return <details>
    <summary>{lanes[row.key][0]}收件与成果</summary>
    <p>本机任务 {row.task} · 第 {row.revision} 版 · 领取 {row.attempts} 次</p>
    {row.receivedAt && <p>最近领取　{when(row.receivedAt)}</p>}
    {row.finishedAt && <p>交回　{when(row.finishedAt)}</p>}
    {report?.details.slice(0,limit).map((text,i)=><p key={i}>{text}</p>)}
    {report?.references.slice(0,limit).map((ref,i)=><p key={i}>{ref.label}　<code>{ref.digest}</code></p>)}
    {report && Math.max(report.details.length,report.references.length)>limit &&
      <button type="button" onClick={()=>more(limit+24)}>继续查看核对明细</button>}
    {row.receipt && <p>本机回执 SHA-256　<code>{row.receipt}</code></p>}
  </details>;
}

export function OrcaLanes({read}:{read:MembersClient["orcaLanes"]}) {
  const [data,show]=useState<View>();
  const [file,pick]=useState<File>();
  const [pin,edit]=useState("");
  const [busy,wait]=useState(false);
  const [error,warn]=useState("");
  const request=useRef<AbortController|null>(null);
  const field=useRef<HTMLInputElement>(null);
  const current=data?.connected ? data : undefined;
  const counts=laneCounts(current?.lanes??[]);
  const ready=!!current && current.lanes[0].state==="new";
  function clear() {
    request.current?.abort();
    request.current=null;
    show(undefined);pick(undefined);edit("");wait(false);warn("");
    if (field.current) field.current.value="";
  }
  useEffect(()=>()=>request.current?.abort(),[]);
  useEffect(()=>{
    if (!current) return;
    let timer:number;
    function expire(end:number) {
      const rest=end-Date.now();
      if (rest<=0) { clear();warn("副本已过期，请从原宿主重新导出。"); }
      else timer=window.setTimeout(()=>expire(end),Math.min(2_000_000_000,rest));
    }
    expire(current.expires);
    return ()=>clearTimeout(timer);
  },[current]);

  async function submit(op:Action, lane?:Lane, select=false) {
    if (request.current || (op!=="inspect" && !current)) return;
    const controller=new AbortController();
    request.current=controller;
    const signal=controller.signal;
    wait(true);warn("");
    const copy=select || current?.mode==="copy";
    const expected=copy ? current?.snapshot ?? pin.trim().toLowerCase() : undefined;
    try {
      let selected;
      if (copy) {
        if (!file || !expected) throw new CopyError("请选择原件并输入导出时保存的摘要。");
        const body=await copyBody(file,expected,signal);
        selected={name:body.name,snapshot:body.snapshot,size:body.size,data:body.data};
      }
      if (signal.aborted) return;
      const result=await read({op,selected,lane,seal:op==="inspect"?undefined:current?.seal});
      if (signal.aborted) return;
      if (result.status!==200) {
        if (result.status===409 && typeof result.body?.error==="string" && /[一-龥]/.test(result.body.error))
          throw new CopyError(result.body.error);
        throw Error();
      }
      show(readLanes(result.body,expected,current));
      edit("");
    } catch(e) {
      if (signal.aborted) return;
      show(copy ? {version:1,connected:false,actionAllowed:false,liveDispatch:false} : undefined);
      warn(e instanceof CopyError?e.message:"回执暂时无法确认，请重新读取原件和本机任务，勿重复委托。");
    } finally {
      if (request.current===controller) {request.current=null;wait(false);}
    }
  }
  const button=(text:string,op:Action,lane?:Lane)=>
    <button type="button" className="org-link" disabled={busy} onClick={()=>void submit(op,lane)}>{text}</button>;
  return <details className="cd-connections orca-lanes" onToggle={e=>{
    if (e.currentTarget!==e.target) return;
    if (e.currentTarget.open) void submit("inspect");
    else clear();
  }}>
    <summary>Orca 六线复核{current && !ready && <span>已交回 {counts.completed}/6</span>}</summary>
    <p>六条本机频道工作线只读核对这份目标副本。任务和回执保存在个人空间，不外派、不调模型、不替你签收。</p>
    {busy && <p role="status">正在核对本机原账…</p>}
    {!!error && <p role="alert">{error}</p>}
    {!data && !busy && button("重新读取六线任务","inspect")}
    {data && !data.connected && <div className="orca-select">
      <p>选择原版导出的 {copyName} 和另存的摘要。每次操作只把这一份交给本机核对，收起后需重选。</p>
      <input type="file" aria-label="选择六线复核原件" disabled={busy} ref={field} accept=".json"
        onChange={e=>{pick(e.currentTarget.files?.[0]);edit("");warn("");}}/>
      <label>导出时的 SHA-256
        <input type="text" className="org-field" autoComplete="off" spellCheck={false} value={pin}
          onChange={e=>edit(e.target.value)} disabled={busy} maxLength={64}/>
      </label>
      <button type="button" className="org-link" disabled={busy || !file || !pin.trim()}
        onClick={()=>void submit("inspect",undefined,true)}>核对六线原件</button>
    </div>}
    {current && <>
      <p>{current.mode==="copy"?"本次选择":"启动时指定"} · {when(current.at)} · 原目标{phases[current.phase]}</p>
      <p>原件 SHA-256　<code>{current.snapshot}</code></p>
      {!ready && <p role="status">六线已领取 {counts.claimed} 项，已交回 {counts.completed} 项，排队 {counts.queued} 项。</p>}
      {!!counts.blocked && <p role="alert">有 {counts.blocked} 项失败、超时或中断。核对原件后可恢复排队，已交回的任务保留。</p>}
      {!!counts.paused && <p>已暂停 {counts.paused} 项，恢复后需手动开始。</p>}
      <div className="rc-actions">
        {ready && button("委托六线复核","queue")}
        {!!counts.queued && button("办理排队任务","runAll")}
        {!!(counts.queued+counts.active) && button("暂停未办任务","pause")}
        {!!(counts.paused+counts.blocked) && button("恢复排队","resume")}
        {button("重新读取六线任务","inspect")}
        {current.mode==="copy" && <button type="button" onClick={()=>{clear();show({version:1,connected:false,actionAllowed:false,liveDispatch:false});}} disabled={busy}>换一份原件</button>}
      </div>
      <ul key={current.snapshot}>
        {current.lanes.map(row=><li key={row.key} data-lane={row.key}>
          <div><bdi>{lanes[row.key][0]}</bdi><span>{laneStates[row.state]}</span></div>
          <p>{row.report?.summary??lanes[row.key][1]}</p>
          {row.report?.issues.map((issue,i)=><p className="lane-issue" key={i} role="alert">{issue}</p>)}
          {row.state==="queued" && button("只办"+lanes[row.key][0],"run",row.key)}
          {row.task && <Receipt row={row}/>}
        </li>)}
      </ul>
      <p>回执用于核对本机处理经过，无法据此核实原件签名或外部 Orca 服务是否在线。</p>
    </>}
  </details>;
}
