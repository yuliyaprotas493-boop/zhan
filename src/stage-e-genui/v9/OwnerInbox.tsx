import {useState} from "react";
import {ApprovalInbox} from "./ApprovalInbox";
import {ChannelDesk} from "./ChannelDesk";
import {ReplyIncidents} from "./ReplyIncidents";
import {RoomContext} from "./RoomContext";
import {WishList} from "./Wishes";
import type {MuseV9Model} from "./shellModel";
import "./styles/owner-inbox.css";

type Source="approval"|"incident"|"compression"|"channel"|"idea";

// Keep the original views mounted. Looking at another source must not drop a
// half-written response, clear a receipt, or create another permission request.
export function OwnerInbox({m}:{m:MuseV9Model}) {
  const [selected,pick]=useState<Source>();
  const [channelProblem,reportChannel]=useState(false);
  const a=m.org.attention;
  const sources:[Source,string,number|null|undefined][]=[
    ["approval","权限申请",a?.approvals],["incident","中断回复",a?.incidents],
    ["compression","上下文压缩",a?.context],["channel","频道处置",a?.channels],["idea","想法",m.ideasPending]
  ];
  const visible=(key:Source)=>!selected || key===selected;
  const groups=sources.filter(([key,,count])=>key===selected || count===null || !!count);
  const partial=a?.partial || !!m.topics.error || channelProblem;
  const ready=!!a && !m.topics.loading;
  const count=m.waitingForOwner+m.ideasPending;
  return <>
    <div className="owner-inbox" role="region" aria-label="待我定分类">
      {(groups.length>0 || selected) && <div className="oi-nav">
        <button type="button" aria-pressed={!selected} onClick={()=>pick(undefined)}>全部{partial ? " · 已核对" : ""} {count}</button>
        {groups.map(([key,name,n])=><button key={key} type="button" aria-pressed={key===selected}
          onClick={()=>pick(key===selected?undefined:key)}>{name} {n??"待核"}</button>)}
      </div>}
      {partial && <p role="status">还有来源未能核对，暂时只列出已找到的事项。<button type="button"
        onClick={()=>{m.org.refreshNow();if (m.topics.error) m.topics.load();}}>重新核对待定事项</button></p>}
      {ready && !partial && !m.pendingCount && <p>当前没有需要你决定的事项。</p>}
      {ready && !partial && !!count && selected && !groups.find(([key])=>key===selected)?.[2] &&
        <p role="status">这类事项已处理完。<button type="button" onClick={()=>pick(undefined)}>看其他 {count} 项</button></p>}
    </div>
    <div hidden={!visible("approval")}><ApprovalInbox m={m}/></div>
    <div hidden={!visible("incident")}><ReplyIncidents m={m}/></div>
    <div hidden={!visible("compression")}><RoomContext m={m} pending/></div>
    {m.members && <div hidden={!visible("channel")}><ChannelDesk client={m.members} mode="待我定" attention={a}
      changed={m.org.refreshNow} onProblem={reportChannel}/></div>}
    <div hidden={!visible("idea")}><WishList m={m}/></div>
  </>;
}
