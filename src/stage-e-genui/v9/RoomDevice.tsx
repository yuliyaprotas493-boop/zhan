import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { observeLine, readLine } from "../workbenchEvents";
import "./styles/roomDevice.css";
import { SnapshotFiles } from "./SnapshotFiles";
import { SourceWatch } from "./SourceWatch.tsx";

type Props = {section?:string;read:()=>Promise<unknown>; back:()=>void; snapshots?:(body?:unknown)=>Promise<unknown>; changed?:()=>void; sources?:(body?:unknown)=>Promise<unknown>};
type Capacity = {total:number; available:number} | null;
type Snapshot = {
  version:1; actionAllowed:false; at:number;
  space:{journal:number|null; volume:Capacity};
  group:{cpu:number|"max"|null; memory:number|"max"|null; current:number|null; affinity:number|null};
  host:{cpus:number|null; load:number[]|null; memory:Capacity};
};

const missing = "未测";
const valid = (n:unknown):n is number => typeof n === "number" && Number.isFinite(n) && n >= 0;
function amount(n:unknown) {
  if (!valid(n)) return missing;
  if (n === 0) return "0 KiB";
  if (n < 1024) return "不足 1 KiB";
  const unit = Math.min(4,Math.floor(Math.log2(n)/10));
  const size = n / 1024**unit;
  return size.toLocaleString("zh-CN",{maximumFractionDigits:size < 10 ? 2 : 1})+
    " "+["","KiB","MiB","GiB","TiB"][unit];
}
function cores(n:unknown) {
  return valid(n) && Number.isSafeInteger(n) && n > 0 ? n+" 个" : missing;
}
function ceiling(n:unknown, cpu=false) {
  if (n === "max") return "可见层未设上限";
  if (!cpu) return amount(n);
  if (!valid(n) || !n) return missing;
  return (n < .01 ? "不足 0.01" : n.toLocaleString("zh-CN",{maximumFractionDigits:2}))+" 核等效";
}
function loads(values:unknown) {
  return Array.isArray(values) && values.length === 3 && values.every(valid)
    ? values.map(n => n.toFixed(2)).join(" / ") : missing;
}

function section(title:string, rows:[string,string][], note:string) {
  return <section>
    <h4>{title}</h4>
    <dl>{rows.map(([key,value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
    <p className="org-hint">{note}</p>
  </section>;
}

function Details({snapshot}:{snapshot:Snapshot}) {
  const {space,group,host,at} = snapshot;
  return <>
    <p className="org-hint rd-time">{new Date(at).toLocaleString("zh-CN",{hour12:false})} 采集</p>
    {section("当前空间",[
      ["讨论记录占用",amount(space.journal)],
      ["所在磁盘可用",amount(space.volume?.available)],
      ["所在磁盘容量",amount(space.volume?.total)],
    ],"讨论占用含数据库预留空间，不含日志和工程文件。磁盘容量与其他数据共用。")}
    {section("运行环境",[
      ["CPU 配额上限",ceiling(group.cpu,true)],
      ["可调度的逻辑处理器",cores(group.affinity)],
      ["当前组内存占用",amount(group.current)],
      ["内存上限",ceiling(group.memory)],
    ],"上限取当前资源组和可见上层中较低的配额。同组程序共享资源。")}
    {section("主机",[
      ["逻辑处理器",cores(host.cpus)],
      ["平均负载",loads(host.load)],
      ["可用内存",amount(host.memory?.available)],
      ["内存总量",amount(host.memory?.total)],
    ],"平均负载依次对应最近 1、5、15 分钟。主机数据包含其他程序的使用情况。")}
  </>;
}

function PushLine() {
  const state=useSyncExternalStore(observeLine,readLine);
  return section("实时推送",[
    ["工作台",({waiting:"等待连接",streaming:"已连接",retrying:"断线重连中",stopped:"已停止"})[state.state]],
    ["最近一次信号",state.last ? new Date(state.last).toLocaleTimeString("zh-CN",{hour12:false}) : "尚未收到"],
    ["本次断线",state.interruptions+" 次"],
    ["对话变更",state.changed+" 次"],
    ["断线续传",state.resumed+" 次"],
    ["重新核对全量",state.synced+" 次"],
  ],"仅统计本次打开工作台后的刷新信号。消息送达以原话题的记录为准。");
}

export function RoomDevice({read,back,sources,snapshots,changed,section}:Props) {
  const [snapshot, show] = useState<Snapshot>();
  const [failed, fail] = useState(false);
  const [revision, refresh] = useState(0);
  const reader = useRef(read);
  reader.current = read;
  useEffect(() => {
    let live = true;
    // A parent render can replace the callback. Only explicit refresh samples again.
    void Promise.resolve().then(async () => {
      if (!live) return;
      const data = await reader.current() as Snapshot;
      if (!live) return;
      if (data?.version !== 1 || data.actionAllowed !== false || !data.space || !data.host || !data.group ||
          !valid(data.at) || !Number.isFinite(new Date(data.at).getTime())) fail(true);
      else show(data);
    }).catch(() => {if (live) fail(true);});
    return () => {live = false;};
  }, [revision]);

  return <section className="room-paper room-device" aria-label="设备与存储">
    <div className="rd-scroll">
      <h3 onDoubleClick={back}>设备与存储</h3>
      <PushLine/>
      {snapshots && <SnapshotFiles initial={section==="snapshots"} read={snapshots} changed={()=>{changed?.();refresh(n=>n+1)}}/>}
      {sources && <SourceWatch initial={section==="health"} show="health" read={sources} revision={revision}/>}
      {snapshot ? <Details snapshot={snapshot}/> :
        <p className="org-hint" role={failed ? "alert" : "status"}>{failed ?
          "暂时无法核对本机信息，请稍后刷新。" : "正在读取本机信息…"}</p>}
    </div>
    <div className="room-actions">
      <button type="button" onClick={back}>返回</button>
      <button type="button" className="btn-primary" disabled={!failed && !snapshot}
        onClick={() => {show(undefined);fail(false);refresh(n => n+1);}}>刷新</button>
    </div>
  </section>;
}
