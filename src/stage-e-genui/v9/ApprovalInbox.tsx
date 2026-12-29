import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { FeishuReminder } from "./FeishuReminder";

const providers={
  "claude-code":"Claude",codex:"Codex",qoder:"Qoder","qoder-cn":"Qoder CN",
  zcode:"ZCode",gemini:"Gemini",opencode:"OpenCode","opencode-acp":"OpenCode ACP"
};
const kinds={permission:"权限申请",question:"提问",plan:"方案"};
const labels={pending:"待你核对",native:"请在原客户端核对",expired:"已过期",
  unconfirmed:"已到期，拒绝是否送达待核对",sent:"拒绝已写入，尚无插件归档回执",archived:"插件已归档拒绝",other:"已结束，拒绝结果待核对"};
type Entry={id:string;agent:keyof typeof providers;kind:keyof typeof kinds;state:keyof typeof labels;
  createdAtMs:number;expiresAtMs:number};
type Inbox={enabled:boolean;rows:Entry[];truncated:boolean;incomplete:boolean};

function read(data:Record<string,unknown>):Inbox {
  if(data?.version!==1 || data.actionAllowed!==false || data.liveDispatch!==false ||
      typeof data.enabled!=="boolean" || typeof data.truncated!=="boolean" || typeof data.incomplete!=="boolean" ||
      !Array.isArray(data.rows) || data.rows.length>48 || new Set(data.rows.map(r=>r?.id)).size!==data.rows.length ||
      data.rows.some(r=>!r || typeof r.id!=="string" || !/^[0-9a-f]{64}$/.test(r.id) ||
        !Object.hasOwn(providers,r.agent) || !Object.hasOwn(kinds,r.kind) || !Object.hasOwn(labels,r.state) ||
        !Number.isSafeInteger(r.createdAtMs) || !Number.isSafeInteger(r.expiresAtMs) ||
        r.createdAtMs>=r.expiresAtMs || r.expiresAtMs>=8640000000000000 ||
        r.state==="pending" && (r.kind!=="permission" || r.agent==="opencode-acp")))
    throw new Error("插件回执无法核对，请回原客户端查看。");
  return data as Inbox;
}
const time=(n:number)=>new Date(n).toLocaleTimeString("zh-CN",{hour12:false});

export function ApprovalInbox({m}:{m:MuseV9Model}) {
  const [view,show]=useState<Inbox>();
  const [message,tell]=useState("");
  const [busy,setBusy]=useState(false);
  const [last,setLast]=useState<Entry>();
  const [,syncClock]=useState(0);
  const [checked,setChecked]=useState(0);
  const ticket=useRef(0);
  const api=useRef(m.org.approvals);
  api.current=m.org.approvals;
  const [refresh,again]=useState(0);
  useEffect(()=>{
    if(busy) return;
    const token=++ticket.current;
    let delay:number|undefined;
    const run=async()=>{
      try {
        const data=read(await api.current());
        if(ticket.current!==token) return;
        show(data);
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
  },[refresh,busy,m.members,checked]);
  useEffect(()=>{
    const now=Date.now();
    const next=view?.rows.filter(r=>r.state==="pending" && r.expiresAtMs>now)
      .sort((a,b)=>a.expiresAtMs-b.expiresAtMs)[0];
    if (!next) return;
    const timer=window.setTimeout(()=>syncClock(n=>n+1),next.expiresAtMs-now+20);
    return ()=>window.clearTimeout(timer);
  },[view]);
  async function deny(row:Entry) {
    if(busy || row.state!=="pending") return;
    if (Date.now()>=row.expiresAtMs) {tell("申请已过期，请回原客户端核对。");return}
    setLast(row);
    setChecked(Date.now());
    setBusy(true);
    tell("");
    try {
      show(read(await api.current({id:row.id,choice:"deny"})));
    } catch {
      show(undefined);
      tell("暂时无法确认拒绝结果，请先核对记录。");
    } finally {
      setBusy(false);
      m.org.refreshNow();
    }
  }
  const receipt=last && view?.rows.find(r=>r.id===last.id);
  const pending=view?.rows.filter(r=>r.state==="pending")??[];
  const past=view?.rows.filter(r=>r.state!=="pending")??[];
  function line(r:Entry) {
    const live=r.state==="pending" && Date.now()<r.expiresAtMs;
    return <details key={r.id}>
      <summary>{providers[r.agent]} · {kinds[r.kind]}　{r.state==="pending"&&!live?labels.expired:labels[r.state]}　{time(r.createdAtMs)}</summary>
      <p>本机编号 {r.id.slice(0,10)}　{new Date(r.createdAtMs).toLocaleDateString("zh-CN")} {time(r.createdAtMs)} 收到，{time(r.expiresAtMs)} 截止。</p>
      {live && <>
        <p>请到原客户端核对申请内容。拒绝只针对这一次。要同意，请在原客户端操作。</p>
        <button type="button" className="btn-touch btn-ghost" disabled={busy}
          onClick={()=>void deny(r)}>拒绝本次申请</button>
        <FeishuReminder kind="approval" source={[r.id]} disabled={busy}/>
      </>}
      {!live && r.state==="pending" && <p>已过截止时间，请刷新。</p>}
    </details>;
  }
  if(view && !view.enabled) return null;
  return <section className="change-details local-approvals" aria-label="本机插件收件箱" aria-busy={busy}>
    <strong>本机权限申请{view && " · "+pending.length}</strong>
    {message && <p role="status">{message}</p>}
    {last && !busy && <p role="status">{providers[last.agent]} · {time(last.createdAtMs)}　{receipt &&
      ["sent","archived","unconfirmed"].includes(receipt.state) ? labels[receipt.state] :
      "未能确认本次拒绝结果，请在原客户端核对。"}</p>}
    {view && !view.rows.length && <p>暂时没有收到插件申请。</p>}
    {view?.incomplete && <p>部分记录无法核对，请回原客户端查看。</p>}
    {view?.truncated && <p>这里只列出部分记录，请同时查看原客户端。</p>}
    {pending.map(line)}
    {!!past.length && <details>
      <summary>回执与其他事项 · {past.length}</summary>
      {past.map(line)}
    </details>}
    <button type="button" className="btn-touch btn-ghost" disabled={busy} onClick={()=>again(n=>n+1)}>刷新权限申请</button>
  </section>;
}
