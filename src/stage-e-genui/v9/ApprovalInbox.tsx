import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { FeishuReminder } from "./FeishuReminder";
import { ApprovalBreakdown } from "./approvalBreakdown";
import { safeCopyText } from "./storage";
import {clients,clientStatus,effective,hooks,kinds,labels,providers,readInbox,setup,snippet,startup,
  type Client,type Entry,type Hook,type Inbox} from "./approvalGuide";
import "./styles/approval-inbox.css";

const time=(n:number)=>new Date(n).toLocaleTimeString("zh-CN",{hour12:false});

function Copy({text,label}:{text:string;label:string}) {
  const [copied,set]=useState<{text:string;ok:boolean}>();
  return <div className="ag-actions">
    <button type="button" onClick={async()=>set({text,ok:await safeCopyText(text)})}>{label}</button>
    {copied?.text===text && <span role="status">{copied.ok ? "已复制，尚未执行。" : "未能复制，请手动选择上面的内容。"}</span>}
  </div>;
}

function HookTemplate({agent}:{agent:Hook}) {
  const [kit,install]=useState("");
  const [box,inbox]=useState("");
  const config=setup[agent], plugin=agent==="opencode";
  const fragment=snippet(agent,kit,box);
  return <details className="ag-template" onToggle={e=>{
    if(e.target===e.currentTarget && !e.currentTarget.open) {install("");inbox("");}
  }}>
    <summary>{plugin ? "核对插件和环境变量" : "生成权限事件配置"}</summary>
    <p>{config.note}</p>
    <p>{plugin ? "配套插件" : "客户端配置"} <code>{plugin && fragment ? kit+"/" : ""}{config.file}</code></p>
    <p>{plugin ? "接收事件" : "追加到事件数组"} <code>{config.at}</code></p>
    <p>只在本页生成片段，不读取目录、不安装插件。收件箱请用启动终端显示的绝对路径，不要粘贴连接链接或密钥。</p>
    <label>安装包目录<input type="text" spellCheck={false} autoComplete="off" maxLength={1024}
      placeholder="含 start.py 的绝对路径" value={kit} onChange={e=>install(e.target.value)}/></label>
    <label>收件箱目录<input type="text" spellCheck={false} autoComplete="off" maxLength={1024}
      placeholder="以 /approval-inbox 结尾" value={box} onChange={e=>inbox(e.target.value)}/></label>
    {fragment ? <>
      <p>{plugin ? "仅在启动 OpenCode 的终端使用。确认两项变量都生效后再加载配套插件。" :
        "先核对客户端版本支持此事件。只追加这一项，保留其他设置和已有钩子。"}</p>
      <pre><code>{fragment}</code></pre>
      <Copy text={fragment} label={plugin ? "复制环境变量" : "复制配置片段"}/>
    </> : kit && box && <p role="status">请核对两个绝对路径。不要使用相对路径、上级目录或末尾斜线。</p>}
  </details>;
}

function Guide({view,locate,readAt}:{view?:Inbox;locate:(row:Entry)=>void;readAt:number}) {
  const [client,choose]=useState<Client>("claude-code");
  const {row,label,line}=clientStatus(client,view);
  const count=hooks.filter(key=>clientStatus(key,view).row).length;
  const checked=hooks.filter(key=>clientStatus(key,view).line).length;
  return <div className="ag-content">
    <p>{!view ? "本机收件状态待核对。" : view.enabled ?
      "本机收件已开启。本页有 "+count+" 家插件的记录，"+(checked>count?"本次共核对 "+checked+" 家，":"")+"不能据此确认当前在线。" :
      "本机收件未开启。启用收件和配置客户端是两个步骤。"}
      {view && readAt>0 && <small>核对于 {time(readAt)}</small>}</p>
    <label>审批客户端
      <select value={client} onChange={e=>choose(e.target.value as Client)}>
        {(Object.keys(clients) as Client[]).map(key=><option key={key} value={key}>
          {clients[key]} · {clientStatus(key,view).label}
        </option>)}
      </select>
    </label>
    <div className="ag-current">
      <strong>{clients[client]} · {label}</strong>
      {line && !row && <p>本页未列出该客户端的明细，请回原客户端核对。</p>}
      {row && <>
        <p>{kinds[row.kind]} · {new Date(row.createdAtMs).toLocaleString("zh-CN",{hour12:false})}</p>
        <button type="button" onClick={()=>locate(row)}>{row.state==="pending" ? "定位这次申请" : "查看这条记录"}</button>
      </>}
    </div>
    {client==="minimax" || client==="opencode-acp" ?
      <p>{client==="minimax" ? "MiniMax 没有审批插件，权限请求走 ACP。" : "OpenCode ACP 与 OpenCode 插件分开核对。"}
        请在原客户端处理。本页不能发起 ACP 会话。</p> : <>
      {!view?.enabled && <details>
        <summary>开启个人空间收件</summary>
        <p>保存工作后，用原个人空间的启动命令加上 <code>--local-approvals</code>。若指定过数据目录，保留原来的 <code>--data</code> 参数。</p>
        <p>默认个人空间可在安装包目录运行</p>
        <pre><code>{startup}</code></pre>
        <Copy label="复制默认启动命令" text={startup}/>
        <p>在启动终端找到收件箱目录。只给要接入的客户端使用。</p>
      </details>}
      <HookTemplate agent={client}/>
      <p>下次原客户端询问权限时，在这里刷新并核对来源和时间。仅可拒绝本次申请。同意、提问、方案或难以区分的申请请回原客户端处理。</p>
      <p>拒绝写入后，在「回执与其他事项」查找同一条申请。只有「插件已归档拒绝」能确认这次归档。还可在「事件流与记忆审计」筛选本机审批。</p>
    </>}
  </div>;
}

export function ApprovalInbox({m}:{m:MuseV9Model}) {
  const [expanded,expand]=useState(m.surface==="inbox");
  useEffect(()=>{expand(m.surface==="inbox");},[m.surface]);
  const watching=m.org.attention?.approvals!==undefined || expanded;
  const [readAt,markRead]=useState(0);
  const history=useRef<HTMLDetailsElement>(null);
  const records=useRef(new Map<string,HTMLDetailsElement>());
  const [view,show]=useState<Inbox>();
  const [message,tell]=useState("");
  const [busy,setBusy]=useState(false);
  const [last,setLast]=useState<Entry>();
  const [clock,syncClock]=useState(0);
  const [checked,setChecked]=useState(0);
  const ticket=useRef(0);
  const api=useRef(m.org.approvals);
  api.current=m.org.approvals;
  const [refresh,again]=useState(0);
  useEffect(()=>{
    if(busy || !watching) return;
    const token=++ticket.current;
    let delay:number|undefined;
    const run=async()=>{
      try {
        const data=readInbox(await api.current());
        if(ticket.current!==token) return;
        show(data);markRead(Date.now());
        tell("");
        if(data.enabled) {
          const waiting=data.rows.some(r=>r.state==="sent" && r.expiresAtMs>Date.now() && Date.now()-checked<15000);
          delay=window.setTimeout(run,waiting ? 2000 : 10000);
        }
      } catch {
        if(ticket.current===token) {show(undefined);tell("未能读取本机插件收件箱，请刷新或回原客户端核对。")}
      }
    };
    void run();
    return ()=>{ticket.current++;window.clearTimeout(delay)};
  },[refresh,busy,m.members,checked,watching]);
  useEffect(()=>{
    const now=Date.now();
    const next=view?.rows.filter(r=>(r.state==="pending" || r.state==="sent") && r.expiresAtMs>now)
      .sort((a,b)=>a.expiresAtMs-b.expiresAtMs)[0];
    const due=view?.breakdown?.nextExpiry??next?.expiresAtMs;
    if (!due || busy || !watching) return;
    const timer=window.setTimeout(()=>{
      syncClock(n=>n+1);
      if (view?.breakdown) again(n=>n+1);
    },Math.min(86400000,Math.max(due<=now?1000:20,due-now+20)));
    return ()=>window.clearTimeout(timer);
  },[view,clock,busy,watching]);
  async function deny(row:Entry) {
    if(busy || row.state!=="pending") return;
    if (Date.now()>=row.expiresAtMs) {tell("申请已过期，请回原客户端核对。");return}
    setLast(row);
    setChecked(Date.now());
    setBusy(true);
    tell("");
    try {
      show(readInbox(await api.current({id:row.id,choice:"deny"})));
      markRead(Date.now());
    } catch {
      show(undefined);
      tell("暂时无法确认拒绝结果，请先核对记录。");
    } finally {
      setBusy(false);
      m.org.refreshNow();
    }
  }
  const now=Date.now();
  const staleCounts=!!view?.breakdown?.nextExpiry && view.breakdown.nextExpiry<=now;
  const liveView=watching && view ? {...view,rows:view.rows.map(r=>effective(r,now)),
    breakdown:staleCounts?undefined:view.breakdown} : undefined;
  const receipt=last && liveView?.rows.find(r=>r.id===last.id);
  const pending=liveView?.rows.filter(r=>r.state==="pending")??[];
  const past=liveView?.rows.filter(r=>r.state!=="pending")??[];
  function locate(row:Entry) {
    const item=records.current.get(row.id);
    if (!item) return;
    if (history.current?.contains(item)) history.current.open=true;
    item.open=true;
    item.querySelector("summary")?.focus({preventScroll:true});
    item.scrollIntoView({block:"center"});
  }
  function line(r:Entry) {
    const live=r.state==="pending" && Date.now()<r.expiresAtMs;
    return <details key={r.id} ref={node=>{if (node) records.current.set(r.id,node);else records.current.delete(r.id);}}>
      <summary>{providers[r.agent]} · {kinds[r.kind]}　{r.state==="pending"&&!live?labels.expired:labels[r.state]}　{time(r.createdAtMs)}</summary>
      <p>本机编号 {r.id.slice(0,10)}　{new Date(r.createdAtMs).toLocaleDateString("zh-CN")} {time(r.createdAtMs)} 收到，{time(r.expiresAtMs)} 截止。</p>
      {live && <>
        <p>请到原客户端核对申请内容。拒绝只针对这一次。要同意，请在原客户端操作。</p>
        <button type="button" className="btn-touch btn-ghost" disabled={busy}
          onClick={()=>void deny(r)}>拒绝本次申请</button>
        <FeishuReminder kind="approval" source={[r.id]} expiresAtMs={r.expiresAtMs} disabled={busy}/>
      </>}
      {!live && r.state==="pending" && <p>已过截止时间，请刷新。</p>}
    </details>;
  }
  return <section className="change-details local-approvals" aria-label="本机插件收件箱" aria-busy={busy}>
    {watching && message && <p role="status">{message}</p>}
    {watching && last && !busy && <p role="status">{providers[last.agent]} · {time(last.createdAtMs)}　{receipt &&
      ["sent","archived","unconfirmed"].includes(receipt.state) ? labels[receipt.state] :
      !receipt && liveView?.truncated ? "这条申请未列在本页，请回原客户端核对单条回执。" :
      "未能确认本次拒绝结果，请在原客户端核对。"}</p>}
    {liveView?.enabled && <>
    <strong>本机权限申请 · {staleCounts?"重新核对中":liveView.breakdown?.pending??pending.length}</strong>
    {staleCounts && <p>有申请已到期，正在重新核对各客户端的数量。</p>}
    <ApprovalBreakdown view={liveView}/>
    {!liveView.rows.length && !liveView.incomplete && !liveView.truncated && <p>暂时没有收到插件申请。</p>}
    {liveView.incomplete && <p>部分记录无法核对，请回原客户端查看。</p>}
    {liveView.truncated && (!liveView.breakdown || liveView.breakdown.scanLimited) &&
      <p>这里只列出部分记录，请同时查看原客户端。</p>}
    {pending.map(line)}
    {!!past.length && <details ref={history}>
      <summary>回执与其他事项 · {past.length}</summary>
      {past.map(line)}
    </details>}
    </>}
    {watching && <button type="button" className="btn-touch btn-ghost" disabled={busy}
      onClick={()=>again(n=>n+1)}>刷新权限申请</button>}
    {(m.surface==="inbox" || watching || expanded) && <details className="approval-guide" open={expanded} onToggle={e=>{
      if (e.target===e.currentTarget) expand(e.currentTarget.open);
    }}>
      <summary>接入本机审批</summary>
      {expanded && <Guide view={liveView} readAt={readAt} locate={locate}/>}
    </details>}
  </section>;
}
