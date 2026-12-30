import {useEffect,useRef,useState} from "react";
import type {LocalOrder} from "./localGoals";
import type {MembersClient} from "./membersClient";
import {copyBody,CopyError,copyName,phases} from "./orcaEvidence.ts";
import {boundFacts,laneCounts,lanes,laneStates,passage,readLanes,type SourceText,type Action,type Lane,type Order,type Review,type Row,type View} from "./orca_lanes.ts";
import "./styles/orca-lanes.css";

const when=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});

function Positions({row,text}:{row:Row;text:SourceText}) {
  const [index,pick]=useState<number>();
  const marks=row.facts?.marks;
  if (!marks?.length) return null;
  return <div className="lg-positions">
    {marks.map((m,i)=>{
      const excerpt=index===i?passage(text,m):undefined;
      return <div key={i}>
        <button type="button" data-locate={i} className="org-link" aria-expanded={!!excerpt}
          onClick={()=>pick(excerpt?undefined:i)}>
          {m.source==="input"?"原话":"原稿"}第 {m.line} 行 · {m.label}
        </button>
        {excerpt && <p>{excerpt.before}<mark>{excerpt.match}</mark>{excerpt.after}</p>}
      </div>;
    })}
  </div>;
}

function Receipt({row,text}:{row:Row;text?:SourceText}) {
  const [limit,more]=useState(12);
  const report=row.report;
  return <details>
    <summary>{lanes[row.key][0]}收件与成果</summary>
    {text && <>
      <Positions row={row} text={text}/>
      <p>回执记载　{row.key==="console"?"导出时":""}{report?.summary}</p>
    </>}
    <p>本机任务 {row.task} · 记录版本 {row.revision} · 领取 {row.attempts} 次</p>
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
      <p>选择原版导出的 {copyName}，大小不超过 16 MiB。每次操作只把这一份交给本机核对，收起后需重选。</p>
      <input hidden type="file" aria-label="选择六线复核原件" disabled={busy} ref={field} accept=".json"
        onChange={e=>{pick(e.currentTarget.files?.[0]);edit("");warn("");e.target.value="";}}/>
      <button type="button" className="org-link" disabled={busy} onClick={()=>field.current?.click()}>
        {file ? "重新选择原件" : "选择复核原件"}
      </button>
      {file && <p>{file.name===copyName ? "已选 "+copyName+" · "+file.size.toLocaleString()+" 字节" : "文件名不符，请选择 "+copyName}</p>}
      <label>导出时的 SHA-256
        <textarea className="org-field" rows={3} autoComplete="off" spellCheck={false} value={pin}
          onChange={e=>edit(e.target.value)} disabled={busy} maxLength={64}/>
      </label>
      <button type="button" className="org-link" disabled={busy || file?.name!==copyName || !pin.trim()}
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

// Same channel claims as the file picker. No file upload, consent inferred from opening a goal, or acceptance action.
export function OrderLanes({item,read,busy}:{item:LocalOrder;read:MembersClient["orcaLanes"];busy:boolean}) {
  const [current,show]=useState<Review>();
  const [original,source]=useState<SourceText>();
  const [error,warn]=useState("");
  const [working,wait]=useState(false);
  const request=useRef<AbortController|null>(null);
  const snapshot=item.proof?.snapshot;
  useEffect(()=>{
    request.current=null;show(undefined);source(undefined);warn("");wait(false);
    return ()=>request.current?.abort();
  },[snapshot,item.id,item.state,item.accepted]);
  useEffect(()=>{
    if (!current) return;
    const timer=window.setTimeout(()=>{
      request.current?.abort();request.current=null;wait(false);
      show(undefined);source(undefined);warn("本单核对期限已过，请重新查看本机办理记录。");
    },Math.max(0,current.expires-Date.now()));
    return ()=>clearTimeout(timer);
  },[current]);
  if (!snapshot || !item.proof?.text || item.proof.expired || !(item.state==="ready" ||
      (item.state==="accepted" && item.proof.ownerVerified))) return null;
  const output=item.proof.text;
  const order:Order={id:item.id,snapshot,state:item.state,accepted:item.accepted};
  const counts=laneCounts(current?.lanes??[]);
  async function review(resume=false) {
    if (request.current || busy) return;
    const controller=new AbortController();
    request.current=controller;wait(true);warn("");
    async function load(op:string, previous?:Review) {
      if (controller.signal.aborted) throw Error();
      const result=await read({op,ownerOrder:{id:order.id,snapshot:order.snapshot},seal:previous?.seal});
      if (controller.signal.aborted || result.status!==200) throw Error();
      const data=readLanes(result.body,undefined,previous,order);
      if (!data.connected) throw Error();
      return data;
    }
    try {
      let opened=await load("inspect");
      if (resume) {
        if (current?.seal!==opened.seal) throw Error();
        opened=await load("resume",opened);
      }
      const result=await load("review",opened);
      const text=await boundFacts(result,item.text,output,item.proof?.step.outputDigest);
      if (!controller.signal.aborted) {source(text);show(result);}
    } catch {
      if (!controller.signal.aborted) {
        show(undefined);source(undefined);
        warn("无法核实本单的当前状态，请重新打开本机办理记录。已交回的任务会保留。");
      }
    } finally {
      if (request.current===controller) {request.current=null;wait(false);}
    }
  }
  return <section className="lg-lanes" aria-label="本机目标六线复核">
    <button className="org-link" type="button" disabled={busy||working} onClick={()=>void review()}>核对本单六条工作线</button>
    {working ? <p role="status">正在核对本单原账…</p> :
      !current && <p>只读本单原件与签收记录，不追加推理，不改变签收状态。</p>}
    {error && <p role="alert">{error}</p>}
    {current && <>
      <p role="status">本机六线已交回 {counts.completed} 项 · 导出时{phases[current.phase]}</p>
      <p>{current.ownerOrder?.state==="accepted"?"当前本人签收已核实":"当前尚未签收"} · 原件导出于 {when(current.at)}</p>
      {!!(counts.blocked+counts.paused) && <>
        <p role="alert">有暂停或未能交回的任务。仅恢复这些工作线，已交回的成果保留。</p>
        <button className="org-link" type="button" disabled={busy||working} onClick={()=>void review(true)}>恢复并核对未办任务</button>
      </>}
      {!!counts.active && <p>有工作线仍在办理，请稍后再核对。</p>}
      {original && <p className="lg-muted">本次按原件定位，点击收件与成果可查看原文。改写、分条和提示用词需人工核对。</p>}
      <ul>{current.lanes.map(row=><li key={row.key} data-lane={row.key}>
        <p><bdi>{lanes[row.key][0]}</bdi>　{row.facts?.summary??(row.report ?
          (row.key==="console"?"导出时":"")+row.report.summary : laneStates[row.state])}</p>
        {row.report?.issues.map((issue,i)=><p className="lane-issue" key={i} role="alert">{issue}</p>)}
        {row.task && <Receipt row={row} text={original}/>}
      </li>)}</ul>
    </>}
  </section>;
}
