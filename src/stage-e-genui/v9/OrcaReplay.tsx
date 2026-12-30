import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { describe, prepareReplay, readReplay, replayAction, replayFile, ReplayFileError, states,
  type Copy, type Replay, type ReplayFile } from "./orcaReplay.ts";
import "./styles/orca-replay.css";

type Request=(body?:unknown)=>Promise<unknown>;
type Action=ReturnType<typeof replayAction>["op"];
const date=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});

function Position({page:r}:{page:Replay}) {
  if (r.history) return <p>正在回看已保留的历史，不改变阅读位置。</p>;
  if (r.state==="older") return <p role="alert">这份副本比上次确认的记录更早。阅读位置保留，请选用更新的副本。</p>;
  if (r.state==="changed") return <p role="alert">同一序号的事件内容已变，不能沿用阅读位置。请核对原始账本。</p>;
  if (r.state==="gap") return <p role="alert">阅读位置在第 {r.position} 条之后。接下来的 {r.floor-r.position!} 条已不在保留范围内。
    请核对当前快照，再决定从哪里继续。</p>;
  if (r.state==="first") return <p>本机还没有这个目标的阅读位置。可以先看保留的事件，也可把当前快照作为以后补读的起点。</p>;
  return <p>{r.origin==="seen"?"已看到第 "+r.position+" 条。":
    r.position?"跟踪起点在第 "+r.position+" 条之后。":"从最早一条起看。"}
    {r.state==="current"?"当前副本没有后续事件。":"这份副本还有 "+(r.latest-r.position!)+" 条可读。"}</p>;
}

function Offline({request}:{request:Request}) {
  const read=useRef(request), pending=useRef<AbortController|null>(null);
  const current=useRef<{copy:ReplayFile;stamp:string}|null>(null);
  const refresh=useRef<()=>void>(()=>{});
  read.current=request;
  const [copy,set]=useState<Copy>();
  const [error,warn]=useState("");
  const [busy,wait]=useState(false);
  const [offline,pause]=useState(!navigator.onLine);
  const [file,pick]=useState<File>();
  const [pin,enter]=useState("");
  const [choosing,choose]=useState(false);
  const [expires,until]=useState<number>();
  const head=useRef<HTMLDivElement>(null);
  function resetForm() {pick(undefined);enter("");choose(false);}
  function forget() {
    current.current=null;
    until(undefined);set(undefined);resetForm();
  }
  function cancel() {
    pending.current?.abort();
    pending.current=null;
    wait(false);
  }
  async function load(op?:Action|"select"|"disconnect",through?:number) {
    // A disconnected network adapter need not make the loopback service
    // unreachable. Explicit reads are still useful, never a queued write.
    const marking=op==="seen" || op==="start" || op==="baseline";
    if (pending.current || (marking && !navigator.onLine)) return;
    const job=new AbortController();
    pending.current=job;
    wait(true);warn("");
    try {
      const prior=copy?.connected?copy:undefined;
      const mounted=current.current;
      let page:Copy;
      if (op==="select") {
        if (!file || !copy?.stamp) throw Error();
        const verified=await prepareReplay(file,pin,job.signal);
        if (job.signal.aborted) return;
        page=readReplay(await read.current({op,stamp:copy.stamp,copy:verified}),undefined,undefined,verified);
        if (job.signal.aborted) return;
        if (!page.connected || !page.stamp || page.stamp===copy.stamp) throw Error();
        current.current={copy:verified,stamp:page.stamp};
        resetForm();
      } else if (op==="disconnect") {
        if (!mounted) throw Error();
        page=readReplay(await read.current({op,stamp:mounted.stamp}));
        if (job.signal.aborted) return;
        if (page.connected || !page.stamp || page.stamp===mounted.stamp) throw Error();
        forget();
      } else {
        const action=op && prior?replayAction(prior,op,through):undefined;
        const body=mounted?{...mounted,...action}:action ?? {};
        const expected=mounted?{stamp:mounted.stamp,snapshot:mounted.copy.snapshot}:undefined;
        page=readReplay(await read.current(body),action,prior?.source,expected);
        if (job.signal.aborted) return;
      }
      set(page);
      until(page.connected?page.expires:undefined);
      if (op) requestAnimationFrame(()=>head.current?.scrollIntoView({block:"nearest"}));
    } catch (e) {
      if (job.signal.aborted) return;
      if (e instanceof ReplayFileError) {warn(e.message);return;}
      if (!op && !navigator.onLine) {
        // Keep only the already checked input for a later re-read. The result
        // and all progress controls disappear; the expiry timer still applies.
        set(undefined);resetForm();
        warn("本机暂时无法核对，已隐藏上次的记录。阅读位置未更改。");
        return;
      }
      forget();
      warn(marking ?
        "没有核对到保存结果。请刷新并重新核对副本，以上次实际保存的位置为准。" :
        "暂时无法核对事件副本。请刷新后检查来源、指定摘要和授权期限。");
    } finally {
      if (!job.signal.aborted) {pending.current=null;wait(false);}
    }
  }
  function expired() {
    if (!expires || Date.now()<expires) return false;
    cancel();forget();warn("副本授权期限已过，请从原宿主重新核对。");
    return true;
  }
  useEffect(()=>{
    if (!expires) return;
    let timer:number;
    function tick() {
      if (!expired()) timer=window.setTimeout(tick,Math.min(expires!-Date.now(),2_000_000_000));
    }
    tick();
    return ()=>clearTimeout(timer);
  },[expires]);
  refresh.current=()=>{if (!expired() && !document.hidden && (!choosing || !copy)) void load();};
  useEffect(()=>{
    // Only re-read after a network interruption. Never retry a confirmation.
    let live=true;
    function lost() {cancel();resetForm();set(undefined);pause(true);warn("");}
    function resumed() {pause(false);refresh.current();}
    function visible() {if (live && !document.hidden && navigator.onLine) refresh.current();}
    window.addEventListener("offline",lost);
    window.addEventListener("online",resumed);
    document.addEventListener("visibilitychange",visible);
    void Promise.resolve().then(visible);
    return ()=>{
      live=false;
      pending.current?.abort();pending.current=null;current.current=null;
      window.removeEventListener("offline",lost);
      window.removeEventListener("online",resumed);
      document.removeEventListener("visibilitychange",visible);
    };
  },[]);
  const r=copy?.connected && !choosing?copy:null;
  const begin=r && !r.history && (r.state==="first" || r.state==="gap");
  return <div className="or-body">
    <div ref={head}>
      <p>只读本人选定的离线副本。不会连接旧主机，也不会在后台发送通知。</p>
      {offline && <>
        <p role="status">已断网。{copy?"本机可用，当前仅供查看。":"可尝试只读本机副本。"}恢复连接后不会自动确认已读。</p>
        <button type="button" disabled={busy} onClick={()=>void load()}>尝试核对本机</button>
      </>}
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">正在核对…</p>}
      {copy?.connected===false && <p>尚未选择事件副本。{!copy.stamp && "请先在本机启动时指定旧版来源和导出摘要。"}</p>}
      {copy?.stamp && (!copy.connected || choosing) && <div className="or-select">
        <p>请选择从原目标导出的 {replayFile}（最多 256 KiB）。核对摘要只能确认文件一致，无法确认之后的变更或撤权。</p>
        <label>选择事件副本文件<input type="file" disabled={busy} accept=".json,application/json"
          onChange={e=>{pick(e.target.files?.[0]);enter("");warn("");}}/></label>
        <label>导出时保存的 SHA-256<input className="org-field" disabled={busy} autoComplete="off" spellCheck={false}
          value={pin} onChange={e=>{enter(e.target.value);warn("");}}/></label>
        <div className="or-actions">
          <button type="button" disabled={busy || !file || !pin.trim()} onClick={()=>void load("select")}>核对并查看</button>
          {choosing && <button type="button" disabled={busy} onClick={()=>{resetForm();warn("");}}>取消更换</button>}
        </div>
      </div>}
      {r && <>
        {r.switched && <p>当前来源或目标与上次不同，阅读位置分别保留。</p>}
        <p>{r.mode==="copy"?"本次选择的事件副本":"启动时绑定的事件副本"} · 来源标记 {r.source}。</p>
        <p>导出于 {date(r.at)}，有效至 {date(r.expires)}。</p>
        <p>目标{states[r.goalState]}，版本 {r.revision}，共 {r.steps.length} 步，待审批或答复 {r.open} 项。</p>
        <p>{r.latest>r.floor?"保留第 "+(r.floor+1)+" 至 "+r.latest+" 条。":"这份副本没有保留事件。"}</p>
        <Position page={r}/>
        {r.mode==="copy" && <div className="or-actions">
          <button type="button" disabled={busy} onClick={()=>choose(true)}>选择新版副本</button>
          <button type="button" disabled={busy} onClick={()=>void load("disconnect")}>断开此副本</button>
        </div>}
      </>}
    </div>
    {r && <>
      {begin && !offline && <div className="or-actions">
        {r.latest>r.floor && <button type="button" disabled={busy} onClick={()=>void load("start")}>
          {r.state==="gap"?"接受断档，":""}从第 {r.floor+1} 条起看</button>}
        <button type="button" disabled={busy} onClick={()=>void load("baseline")}>
          {r.state==="gap"?"按当前快照重设起点":"从当前快照起跟踪"}</button>
      </div>}
      {r.items.map(item=><details key={item.seq} className="or-event">
        <summary><span>{item.seq}</span><bdi>{describe(item,r)}</bdi></summary>
        <p>{date(item.at)}{"revision" in item && "　版本 "+item.revision}</p>
        {!offline && !r.history && <button type="button" disabled={busy} onClick={()=>void load("seen",item.seq)}>已看到第 {item.seq} 条</button>}
      </details>)}
      <div className="or-actions">
        {r.history ? <>
          <button type="button" disabled={busy} onClick={()=>void load()}>返回阅读位置</button>
          {r.after>r.floor && <button type="button" disabled={busy}
            onClick={()=>void load("history",Math.max(r.floor,r.after-20))}>上一页</button>}
          {r.more && <button type="button" disabled={busy} onClick={()=>void load("history",r.through)}>下一页</button>}
        </> : <>
          {!offline && r.state==="pending" && <button type="button" disabled={busy} onClick={()=>void load("seen",r.through)}>
            {r.more?"本页已看完，继续":"本页已看完"}</button>}
          {r.latest>r.floor && <button type="button" disabled={busy} onClick={()=>void load("history")}>回看保留的事件</button>}
        </>}
      </div>
    </>}
    {!offline && !choosing && !r?.history &&
      <button type="button" disabled={busy} onClick={()=>void load()}>刷新事件副本</button>}
  </div>;
}

export function OrcaReplay({m,initial=false}:{m:MuseV9Model;initial?:boolean}) {
  const [open,show]=useState(initial);
  if (!m.personalSpace || !m.org.enabled) return null;
  return <details open={open} className="orca-replay" onToggle={e=>{if(e.currentTarget===e.target)show(e.currentTarget.open);}}>
    <summary>Orca 离线事件回放</summary>
    {open && <Offline request={m.org.replay}/>}
  </details>;
}
