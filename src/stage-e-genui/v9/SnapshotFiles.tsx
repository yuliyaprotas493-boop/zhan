import { useEffect, useRef, useState } from "react";

const titles:Record<string,string>={
  "channel-tasks":"频道任务树","console-attention":"待我定","context-live":"会话水位",queue:"旧版队列",
  "realtime-search-live":"实时搜查","freshness-live":"各环节新鲜度","watchdog-status":"巡检",
  "quota-live":"模型额度","cost-live":"费用记录","snapshot-loop-live":"快照保鲜","orca-live":"Orca 线路",
  "sessions-live":"成员会话","acp-live":"ACP 线路",approvals:"历史审批","crewvela-results":"CrewVela 回件"
};
const label=(name:string)=>titles[name.slice(0,-5)]??name;
const limit=4*1024*1024;
type Entry={name:string;size:number;sha256:string};
type Status={version:1;actionAllowed:false;liveDispatch:false;mode:"folder"|"none"|"selected";
  stamp:string;allowed:string[];files:Entry[]};
export type SnapshotControls={read:(body?:unknown)=>Promise<unknown>;changed:()=>void};
const hex=(s:unknown)=>typeof s==="string" && /^[0-9a-f]{64}$/.test(s);
function checked(value:unknown) {
  const v=value as Status;
  if (v?.version!==1 || v.actionAllowed!==false || v.liveDispatch!==false || !hex(v.stamp) ||
      !["folder","none","selected"].includes(v.mode) || !Array.isArray(v.allowed) ||
      v.allowed.some(n=>typeof n!=="string" || !n.endsWith(".json") || !Object.hasOwn(titles,n.slice(0,-5))) ||
      !Array.isArray(v.files) || (v.files.length>0)!==(v.mode==="selected") ||
      v.files.some(f=>!f || !v.allowed.includes(f.name) || !hex(f.sha256) || !Number.isSafeInteger(f.size) || f.size<=0) ||
      v.files.reduce((n,f)=>n+f.size,0)>limit || new Set(v.files.map(f=>f.name)).size!==v.files.length)
    throw new Error("无法核对本次来源，请重新读取。");
  return v;
}

async function encode(files:File[],allowed:string[]) {
  if (!files.length || new Set(files.map(f=>f.name)).size!==files.length ||
      files.some(f=>!allowed.includes(f.name) || !f.size) || files.reduce((n,f)=>n+f.size,0)>limit)
    throw new Error("请检查文件名、重复文件和总大小。一次最多 4 MiB。");
  const rows=[];
  for(const file of files) {
    const raw=await file.arrayBuffer();
    if (raw.byteLength!==file.size) throw new Error("文件已变化，请重新选择。");
    const bytes=new Uint8Array(raw);
    let binary="";
    for(let i=0;i<bytes.length;i+=16384) binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
    const hash=await crypto.subtle.digest("SHA-256",raw);
    const sha256=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("");
    rows.push({name:file.name,size:file.size,sha256,data:btoa(binary)});
  }
  return rows;
}

export function SnapshotFiles({read,changed,initial=false}:SnapshotControls & {initial?:boolean}) {
  const [open,toggle]=useState(initial);
  const [view,set]=useState<Status>();
  const [busy,wait]=useState(false);
  const [message,tell]=useState("");
  const field=useRef<HTMLInputElement>(null);
  const seq=useRef(0);
  useEffect(()=>{
    if (!open) return;
    const current=seq.current;
    void Promise.resolve().then(()=>{if(seq.current===current) void load();});
    return ()=>{seq.current++;};
  },[open]);
  async function load(change?:File[]|"disconnect") {
    if (busy || (change && (!view || view.mode==="folder"))) return;
    const id=++seq.current;
    wait(true);
    tell("");
    try {
      const files=Array.isArray(change) ? await encode(change,view!.allowed) : undefined;
      if(id!==seq.current) return;
      const next=checked(await read(change ? {op:files?"select":"disconnect",expected:view!.stamp,files} : undefined));
      if(id!==seq.current) return;
      if (files && (next.files.length!==files.length || !files.every(f=>next.files.some(n=>
          n.name===f.name && n.size===f.size && n.sha256===f.sha256))) ||
          change==="disconnect" && next.mode!=="none")
        throw new Error("未能核对已有来源，请刷新。");
      set(next);
      if (change) {
        changed();
        tell(files ? "已核对 "+files.length+" 份原件。请在相应功能里查看内容和时效。" :
          "已断开。本机不再读取这批快照。");
      }
    } catch(e) {
      if (id!==seq.current) return;
      tell(e instanceof Error && /[一-龥]/.test(e.message) ? e.message : "暂时无法核对所选文件，请重新读取。");
      set(undefined);
    } finally {
      if(id===seq.current) wait(false);
    }
  }
  return <section className="source-watch snapshot-files" aria-label="接入旧版快照">
    <button type="button" className="org-link" aria-expanded={open} disabled={busy}
      onClick={()=>{set(undefined);toggle(!open);}}>接入旧版快照</button>
    {open && <>
      {view?.mode==="folder" ? <p>当前读取启动时指定的私有目录。要改成选择文件，请下次启动时不指定目录。</p> :
        view && <>
          <p>选择旧工作台导出的 JSON 原件，可多选，合计最多 4 MiB。请先移除凭据。每次选择会替换整批，工作区切换或关闭后释放原件。</p>
          <p>这里只读快照，不能派发任务。你在「待我定」保存的决定会留在本机。</p>
          {view.files.length>0 && <ul>{view.files.map(f=><li key={f.name}>
            {label(f.name)} · {f.name} · {f.size} 字节
          </li>)}</ul>}
          <input type="file" multiple hidden ref={field} accept=".json" aria-label="选择旧版快照文件"
            onChange={e=>{const f=Array.from(e.currentTarget.files??[]);e.currentTarget.value="";if(f.length) void load(f)}}/>
          <div className="sw-control">
          <button type="button" className="btn-touch btn-ghost" disabled={busy}
            onClick={()=>field.current?.click()}>{view.files.length?"换一批快照":"选择快照文件"}</button>
          {view.mode==="selected" && <button type="button" className="btn-touch btn-ghost" disabled={busy}
            onClick={()=>void load("disconnect")}>断开本批</button>}
          </div>
          <details><summary>接受哪些文件</summary>
            <ul>{view.allowed.map(n=><li key={n}>{label(n)} · {n}</li>)}</ul>
            <p>带独审依据的目标附件与离线回放仍需单独核对导出摘要。</p>
          </details>
        </>}
      {(message || busy) && <p role="status">{busy?"正在核对原件…":message}</p>}
      {!view && !busy && <button type="button" className="btn-touch btn-ghost" onClick={()=>void load()}>重新读取来源</button>}
    </>}
  </section>;
}
