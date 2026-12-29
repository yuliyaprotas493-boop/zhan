import { useState } from "react";
import type { LineGroup } from "./channelDesk";

const when = (time:number)=>new Date(time).toLocaleString("zh-CN",{hour12:false});

function Rows({rows,activity=false}:{rows:LineGroup["rows"];activity?:boolean}) {
  const [limit,more]=useState(12);
  return <>
    {rows.length ? <ul>{rows.slice(0,limit).map((row,i)=><li key={i}>
      <div><bdi>{row.name}</bdi><span>{row.label}</span></div>
      {row.detail && <p>{row.detail}</p>}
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
    <p>仅核对旧版副本。V9 不向这些线路派活，不向原平台发送审批结果。</p>
    {selected.map(group=><Records key={group.source} group={group}/>)}
    <details>
      <summary>核对来源</summary>
      <p>只读取启动时选定的本机目录。本次读到 {selected.map(g=>g.source).join("、")}。</p>
      <p>旧版派活、会话与探测报告保留原文件名。单条审批归档的副本用 approvals.json，单条 CrewVela 结果的副本用 crewvela-results.json。</p>
      <p>多条可用 JSON 对象里的 records 数组逐条保留原记录。请只放本人选定的副本。</p>
    </details>
  </details>}</>;
}
