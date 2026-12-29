import {useEffect, useRef, useState} from "react";
import type { MessageMark } from "./conversationClient";
import {titleOf} from "./conversationClient";
import {shortName} from "./BotMark";
import {moment} from "./OrganizationHome";
import type {MuseV9Model} from "./shellModel";

type Props={m:MuseV9Model};
type Rating=MessageMark["rating"];
type Filter=Rating|"saved";
const labels:Record<Filter,string>={"":"全部",saved:"收藏",useful:"有帮助",check:"待核实"};
type Marked={room:string;turn:number;at:number;actor:string;saved:boolean;rating:Rating;author:string;excerpt:string};
type Page={version:number;rows:Marked[];next:number|null;counts:Record<"all"|"saved"|"useful"|"check",number>};

export function MarkBadge({entry}:{entry?:MessageMark}) {
  if (!entry || !(entry.rating || entry.saved)) return null;
  return <small className="message-mark">{[entry.saved?"已收藏":"",entry.rating && labels[entry.rating]].filter(Boolean).join(" · ")}</small>;
}

export function MarkButtons({m,turn,actor,close}:{m:MuseV9Model;turn:string;actor:string;close:()=>void}) {
  const o=m.org;
  const current:MessageMark=o.turns.find(t=>t.id===turn)?.marks?.[actor] ?? {version:0,saved:false,rating:""};
  const edit=async (value:MessageMark)=>{
    if (await o.markMessage(turn,actor,value)) close();
  };
  return <>
    <button type="button" disabled={o.busy} aria-pressed={current.saved}
      onClick={()=>void edit({...current,saved:!current.saved})}>{current.saved?"取消收藏":"收藏"}</button>
    {actor!=="me" && (["useful","check"] as const).map(r=>
      <button type="button" key={r} disabled={o.busy} aria-pressed={current.rating===r}
        onClick={()=>void edit({...current,rating:current.rating===r?"":r})}>
        {current.rating===r ? "取消"+labels[r] : labels[r]}</button>)}
  </>;
}

export function RoomMarks({m}:Props) {
  const o=m.org;
  const [actor,choose] = useState(o.tool?.actor ?? "");
  const [filter,show] = useState<Filter>("");
  const [cursor,more]=useState<number>();
  const [page,set]=useState<Page>();
  const [loading,wait]=useState(true);
  const [failed,fail]=useState(false);
  const [revision,refresh]=useState(0);
  const read=useRef(o.marks);
  read.current=o.marks;
  useEffect(()=>{
    let open=true;
    fail(false);
    wait(true);
    if (!cursor) set(undefined);
    void read.current({filter,actor:actor||undefined,before:cursor}).then(data=>{
      const next=data as Page;
      if (next?.version!==1 || !Array.isArray(next.rows) || !next.counts ||
          (next.next!==null && (!Number.isSafeInteger(next.next) || next.next >= (cursor??Number.MAX_SAFE_INTEGER)))) throw Error();
      if(open) set(old=>cursor && old ? {...next,rows:[...old.rows,...next.rows]} : next);
    }).catch(()=>{if(open)fail(true);}).finally(()=>{if(open)wait(false);});
    return ()=>{open=false;};
  },[actor,filter,cursor,revision]);
  return <section className="room-paper" aria-label="我的标记">
    <div className="room-trace">
      <div className="org-heading"><h3>我的标记</h3><button type="button" onClick={()=>{more(undefined);refresh(n=>n+1);}}>刷新</button></div>
      <select className="org-field" value={actor} aria-label="按发言人查找" onChange={e=>{more(undefined);choose(e.target.value);}}>
        <option value="">全部发言人</option><option value="me">我</option>
        {o.bots.map(p=><option key={p.id} value={p.id}>{shortName(p)}</option>)}
      </select>
      <div className="room-extras" role="group" aria-label="筛选标记">
        {(["","saved","useful","check"] as const).map(f=><button key={f} type="button"
          aria-pressed={filter===f} onClick={()=>{more(undefined);show(f);}}>
          {labels[f]}{page && " "+page.counts[f||"all"]}</button>)}
      </div>
      <p className="org-hint">标记只留在当前空间，不进入模型上下文。评价只代表你的判断，不算独审结论。</p>
      {page?.rows.map(row=>{
        const room=o.rooms.find(value=>value.id===row.room);
        return <button className="marked-message" type="button" key={row.room+":"+row.turn+":"+row.actor}
          onClick={()=>{if(o.jump(row.room,row.turn))m.forceBookPage(1);}}>
          <small>{room && titleOf(room,o.bots)} · {row.author}　{moment(row.at)}</small>
          <span>{row.excerpt}</span>
          <MarkBadge entry={{saved:row.saved,rating:row.rating,version:0}}/>
        </button>;
      })}
      {loading ? <p role="status">正在读取…</p> : failed ? <p role="alert">暂时读不到标记，请刷新再试。</p> :
        !page?.rows.length ? <p className="org-hint">这里还没有记录。点一句话可以收藏，点成员的回复还可以标记「有帮助」或「待核实」。</p>
        : page.next && <button className="org-link" type="button" onClick={()=>more(page.next!)}>更早的标记</button>}
    </div>
    <div className="room-actions"><button type="button" onClick={()=>o.setTool(undefined)}>返回</button></div>
  </section>;
}
