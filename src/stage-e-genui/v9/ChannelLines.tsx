import { useRef, useState } from "react";
import type { LineGroup } from "./channelDesk";
import { matchesOriginal, seconds, type LocalACP, type LocalCrew } from "./channelLines.ts";

const when = (time:number)=>new Date(time).toLocaleString("zh-CN",{hour12:false});

function Digest({question=false,expected}:{question?:boolean;expected:string}) {
  const text=question?"提问":"回复";
  const input=useRef<HTMLInputElement>(null);
  const [busy,wait]=useState(false);
  const [note,tell]=useState("");
  async function compare(file:File) {
    tell(""); wait(true);
    try {
      tell(await matchesOriginal(file,expected,question) ? text+"原件摘要一致。" : text+"原件摘要不一致，请核对文件和末尾空格。");
    } catch {
      tell("无法核对，请选用不超过 "+(question?"256 字节":"128 KiB")+" 的非空原件。");
    } finally {wait(false);}
  }
  return <>
    <p>{text} SHA-256　<code>{expected}</code></p>
    <input hidden ref={input} type="file" accept=".txt" aria-label={"选择"+text+"原件"} onChange={event=>{
      const file=event.currentTarget.files?.[0];
      event.currentTarget.value="";
      if (file) void compare(file);
    }}/>
    <button type="button" className="org-link" disabled={busy} onClick={()=>input.current?.click()}>
      核对{text}原件
    </button>
    {note && <p role="status">{note}</p>}
  </>;
}

function LocalReceipt({data}:{data:LocalACP|LocalCrew}) {
  const {inferenceMs,usage}=data;
  return <>
    <p>{data.model} · 请求 {data.requests} 次 · 推理 {data.calls} / {data.limit} 次</p>
    {data.mode==="denied" && <p>本机端点在推理前拒绝了请求，没有生成回复。</p>}
    {usage && <p>输入 {usage.prompt} · 输出 {usage.completion} · 合计 {usage.total} 个词元</p>}
    <p>会话总耗时 {seconds(data.elapsedMs)}
      {"firstChunkMs" in data && data.firstChunkMs!==null && <> · 首段回复 {seconds(data.firstChunkMs)}</>}
      {inferenceMs!==null && <> · 推理 {seconds(inferenceMs)}</>}</p>
    {data.requestDigest && <details>
      <summary>核对原文摘要</summary>
      <p>选择对应的 UTF-8 文本原件。仅在浏览器中逐字节核对，保留空格和换行，不上传原件。</p>
      <Digest expected={data.requestDigest} question/>
      {data.replyDigest && <Digest expected={data.replyDigest}/>}
      {"resultDigest" in data && <>
        {data.replyDigest && <p>回复以 CrewVela 保存的文本为准。它会去掉开头和结尾的空白。</p>}
        <p>CrewVela 结果文件 SHA-256　<code>{data.resultDigest}</code></p>
      </>}
    </details>}
  </>;
}

function Rows({rows,activity=false}:{rows:LineGroup["rows"];activity?:boolean}) {
  const [limit,more]=useState(12);
  return <>
    {rows.length ? <ul>{rows.slice(0,limit).map((row,i)=><li key={i}>
      <div><bdi>{row.name}</bdi><span>{row.label}</span></div>
      {row.detail && <p>{row.detail}</p>}
      {row.local && <LocalReceipt key={JSON.stringify(row.local)} data={row.local}/>}
      {row.at!==null && <p>{activity?"上次活动　":""}{when(row.at)}</p>}
    </li>)}</ul> : <p>快照中没有可核对的条目。</p>}
    {limit<rows.length && <button type="button" onClick={()=>more(limit+24)}>查看更多</button>}
  </>;
}

function Records({group}:{group:LineGroup}) {
  const {rows,seats}=group;
  return <details className={seats?"cd-connections":undefined}>
    <summary>{group.title}<span>{seats ? [rows.length ? rows.length+" 个会话" : "",
      seats.length ? seats.length+" 个席位" : ""].filter(Boolean).join(" · ") || "暂无明细" : rows.length}</span></summary>
    {group.at!==null && <p>原记录生成于 {when(group.at)}</p>}
    {group.notice && <p>{group.notice}</p>}
    <p>{group.note}</p>
    {seats ? <>
      {!!rows.length && <details><summary>按会话查看<span>{rows.length}</span></summary>
        <Rows rows={rows} activity/></details>}
      {!!seats.length && <details><summary>按席位查看<span>{seats.length}</span></summary>
        <Rows rows={seats} activity/></details>}
    </> : <Rows rows={rows}/>}
  </details>;
}

export function ChannelLines({groups,approvalsOnly}:{groups:LineGroup[];approvalsOnly:boolean}) {
  const context=!approvalsOnly && groups.find(g=>g.source==="context-live.json");
  const selected=groups.filter(g=>g.source!=="context-live.json" &&
    (!approvalsOnly || ["approvals.json","sessions-live.json"].includes(g.source)));
  return <>{context && <Records group={context}/>}
  {!!selected.length && <details className="cd-connections">
    <summary>{approvalsOnly?"旧版审批接线":"线路与审批"}<span>{selected.length} 份记录</span></summary>
    <p>仅核对所选副本。V9 不向这些线路派活，不向原平台发送审批结果。</p>
    {selected.map(group=><Records key={group.source} group={group}/>)}
    <details>
      <summary>核对来源</summary>
      <p>读取所选目录或本次接入的文件。本次读到 {selected.map(g=>g.source).join("、")}。</p>
      {selected.some(g=>g.source==="acp-live.json") &&
        <p>本机 OpenCode、Qwen Code 与旧版报告均用 acp-live.json。请勿选择含原文的私有回执。</p>}
      {selected.some(g=>g.source==="crewvela-results.json") &&
        <p>本机 CrewVela 请仅选用导出的 crewvela-results.json。结果原件与消息日志含原文，请留在本机。</p>}
      <p>旧版派活、会话与探测报告保留原文件名。单条审批归档的副本用 approvals.json，单条 CrewVela 结果的副本用 crewvela-results.json。</p>
      <p>多条可用 JSON 对象里的 records 数组逐条保留原记录。请只放本人选定的副本。</p>
    </details>
  </details>}</>;
}
