import { useEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { describe, readReplay, replayAction, states, type Copy, type Replay } from "./orcaReplay.ts";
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
  const read=useRef(request), generation=useRef(0), lock=useRef(false);
  read.current=request;
  const [copy,set]=useState<Copy>();
  const [error,warn]=useState("");
  const [busy,wait]=useState(false);
  const head=useRef<HTMLDivElement>(null);
  async function load(op?:Action,through?:number) {
    if (lock.current) return;
    lock.current=true;
    const ticket=++generation.current;
    wait(true);warn("");
    try {
      const prior=copy?.connected?copy:undefined;
      const body=op && prior?replayAction(prior,op,through):undefined;
      const page=readReplay(await read.current(body ?? {}),body,prior?.source);
      if (ticket!==generation.current) return;
      set(page);
      if (op) requestAnimationFrame(()=>head.current?.scrollIntoView({block:"nearest"}));
    } catch {
      if (ticket!==generation.current) return;
      set(undefined);
      warn(op && op!=="history"?"没有核对到保存结果。请刷新，以上次实际保存的位置为准。":
        "暂时无法核对事件副本。请检查来源、指定摘要和授权期限。");
    } finally {
      if (ticket===generation.current) {lock.current=false;wait(false);}
    }
  }
  useEffect(()=>{
    void load();
    return ()=>{generation.current++;lock.current=false;};
  },[]);
  const r=copy?.connected?copy:null;
  const begin=r && !r.history && (r.state==="first" || r.state==="gap");
  return <div className="or-body">
    <div ref={head}>
      <p>只读本人选定的离线副本。不会连接旧主机，也不会在后台发送通知。</p>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">正在核对…</p>}
      {copy?.connected===false && <p>尚未选择事件副本。请先在本机启动时指定旧版来源和导出摘要。</p>}
      {r && <>
        {r.switched && <p>当前来源或目标与上次不同，阅读位置分别保留。</p>}
        <p>来源标记 {r.source}　导出于 {date(r.at)}。</p>
        <p>目标{states[r.goalState]}，版本 {r.revision}，共 {r.steps.length} 步，待审批或答复 {r.open} 项。</p>
        <p>{r.latest>r.floor?"保留第 "+(r.floor+1)+" 至 "+r.latest+" 条。":"这份副本没有保留事件。"}</p>
        <Position page={r}/>
      </>}
    </div>
    {r && <>
      {begin && <div className="or-actions">
        {r.latest>r.floor && <button type="button" disabled={busy} onClick={()=>void load("start")}>
          {r.state==="gap"?"接受断档，":""}从第 {r.floor+1} 条起看</button>}
        <button type="button" disabled={busy} onClick={()=>void load("baseline")}>
          {r.state==="gap"?"按当前快照重设起点":"从当前快照起跟踪"}</button>
      </div>}
      {r.items.map(item=><details key={item.seq} className="or-event">
        <summary><span>{item.seq}</span><bdi>{describe(item,r)}</bdi></summary>
        <p>{date(item.at)}{"revision" in item && "　版本 "+item.revision}</p>
        {!r.history && <button type="button" disabled={busy} onClick={()=>void load("seen",item.seq)}>已看到第 {item.seq} 条</button>}
      </details>)}
      <div className="or-actions">
        {r.history ? <>
          <button type="button" disabled={busy} onClick={()=>void load()}>返回阅读位置</button>
          {r.after>r.floor && <button type="button" disabled={busy}
            onClick={()=>void load("history",Math.max(r.floor,r.after-20))}>上一页</button>}
          {r.more && <button type="button" disabled={busy} onClick={()=>void load("history",r.through)}>下一页</button>}
        </> : <>
          {r.state==="pending" && <button type="button" disabled={busy} onClick={()=>void load("seen",r.through)}>
            {r.more?"本页已看完，继续":"本页已看完"}</button>}
          {r.latest>r.floor && <button type="button" disabled={busy} onClick={()=>void load("history")}>回看保留的事件</button>}
        </>}
      </div>
    </>}
    {!r?.history && <button type="button" disabled={busy} onClick={()=>void load()}>刷新事件副本</button>}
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
