import { useEffect, useRef, useState } from "react";
import type { StationChange, StationView, VersionRef } from "../projectShelf";
import { safeCopyText } from "./storage";

type Props = {
  source: VersionRef; blocked: boolean;
  worktrees: (ref:VersionRef, edit?:StationChange) => Promise<StationView>;
};

export function ProjectWorktrees({source, blocked, worktrees}:Props) {
  const [view,setView] = useState<StationView>();
  const [message,tell] = useState("");
  const [running,setRunning] = useState(false);
  const current = useRef(0);
  const pending = useRef(false);
  useEffect(()=>{
    current.current++;
    pending.current=false;
    setView(undefined);
    setRunning(false);
    tell("");
    return ()=>{ current.current++ };
  },[worktrees]);

  async function act(edit?:StationChange) {
    if (pending.current || blocked) return;
    const id=++current.current;
    pending.current=true;
    setRunning(true);
    tell("");
    try {
      const next=await worktrees(source,edit);
      if (current.current!==id) return;
      setView(next);
      if (edit) {
        const slot=next.stations.find(s=>s.number===edit.station);
        if (slot?.state!==(edit.op==="archive"?"archived":"ready")) throw new Error();
        tell("工位 "+edit.station+({create:" 已建好",archive:" 已归档，文件都在",restore:" 已恢复",recover:" 已接续"}[edit.op]));
      }
    } catch {
      if (current.current===id) {
        setView(undefined);
        tell("暂时无法核对工位。请先刷新，确认授权、签收版和本机改动后再操作。");
      }
    } finally {
      if (current.current===id) { pending.current=false; setRunning(false) }
    }
  }
  const busy=blocked || running;
  const next=Array.from({length:8},(_,i)=>i+1).find(n=>!view?.stations.some(s=>s.number===n));
  const uncertain=view?.stations.some(s=>s.state==="changed");
  const button="btn-touch btn-ghost";
  return <details className="git-worktrees" onToggle={e=>{if(e.target===e.currentTarget && e.currentTarget.open) void act()}}>
    <summary>并行修改 · 本机 Git 工位</summary>
    <p>每个工位从这次签收版单独起步。用编辑器打开目录，改动和提交都留在本机。归档会保留文件，不会合并或派发任务。</p>
    <button type="button" disabled={busy} className={button} onClick={()=>void act()}>刷新工位</button>
    {view?.available && next && !uncertain && <button type="button" className={button} disabled={busy}
      onClick={()=>void act({op:"create",station:next,expected:view.stamp})}>新建工位 {next}</button>}
    <div role="status">{running ? "正在核对签收版与本机目录…" : message}</div>
    {view && !view.available && <p>此设备没有可用的 Git，仍可继续修订。</p>}
    {view?.available && !view.stations.length && <p>还没有工位。最多可建 8 个，已归档的工位也占用名额。</p>}
    {view?.base && <p>共同起点　<code>{view.base.slice(0,10)}</code></p>}
    {view && view.stations.map(s=>{
      const archived=s.state==="archived";
      return <div className="git-station" key={s.number} role="group" aria-label={"工位 "+s.number}>
        <strong>工位 {s.number} · {s.branch}</strong>
        {s.path && s.head ? <>
          <div>{archived?"已归档":"使用中"} · {s.dirty?"有未提交改动":"已保存至 Git"} · 新增 {s.ahead} 次提交</div>
          <details>
            <summary>目录与提交 · {s.head.slice(0,8)}</summary>
            <bdi dir="ltr">{s.path}</bdi>
            <button type="button" className={button} disabled={busy}
              onClick={()=>void safeCopyText(s.path!).then(ok=>tell(ok?"已复制工位目录":"请选中目录文字复制"))}>复制工位目录</button>
            <div>当前提交　<code>{s.head}</code></div>
          </details>
          {s.dirty && !archived ? <div>请先提交改动，再刷新和归档。</div> :
            <button type="button" className={button} disabled={busy}
              onClick={()=>void act({op:archived?"restore":"archive",station:s.number,expected:view.stamp})}>
              {archived?"恢复工位":"归档工位"} {s.number}
            </button>}
        </> : s.state==="incomplete" ? <>
          <p>创建曾中断。只有工位仍在原始起点且没有改动时才能接续。</p>
          <button type="button" className={button} disabled={busy || !view.available}
            onClick={()=>void act({op:"recover",station:s.number,expected:view.stamp})}>接续工位 {s.number}</button>
        </> : <p>工位与登记不一致，已保留现场，请核对本机文件。</p>}
      </div>;
    })}
  </details>;
}
