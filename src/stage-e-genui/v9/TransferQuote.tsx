import {useLayoutEffect,useRef,useState} from "react";
import type {Topic} from "./conversationClient";
import {recipientLabel,transferDraft,type Receipt} from "./roomTransfers.ts";
import "./styles/roomFiles.css";

export type Excerpt = {item:Receipt; actor:string; lines:string[]};
type Props = Excerpt & {room:Topic; currentName?:string; busy:string; notice:string; back:()=>void; take:(selected:Set<number>)=>void};
const size=20;

export function TransferQuote({item,actor,lines,room,currentName,busy,notice,back,take}:Props) {
  const [selected,select]=useState(new Set<number>());
  const [term,find]=useState("");
  const [review,reviewOnly]=useState(false);
  const [page,turn]=useState(0);
  const scroll=useRef<HTMLDivElement>(null);
  const filter=term.trim().toLowerCase();
  const rows=lines.flatMap((line,i)=>(review ? selected.has(i) : !filter || line.toLowerCase().includes(filter)) ? [i] : []);
  const pages=Math.ceil(rows.length/size);
  useLayoutEffect(()=>{if (scroll.current) scroll.current.scrollTop=0;},[page,term,review]);
  let summary="",ok=false;
  if (selected.size) {
    try {
      const draft=transferDraft(room,item,actor,lines,selected,currentName);
      summary="已选 "+selected.size+" 行 · 含出处 "+Array.from(draft.text).length+" / 1200 字";
      ok=true;
    } catch (e) {summary=e instanceof Error ? e.message : "请重新选择。";}
  }
  return <section className="room-files rt-quote" aria-label="引用同区原件">
    <h2><bdi>{item.name}</bdi></h2>
    <p>收件人　<bdi>{recipientLabel(room,item,actor,currentName)}</bdi> · 原件已核对</p>
    <div className="rf-bar rf-search">
      {!review && <input type="search" value={term} aria-label="查找原件内容" placeholder="查找原件内容" autoComplete="off"
        maxLength={120} onChange={e=>{find(e.target.value);turn(0);}}/>}
      <small>{review ? "已选 " : filter ? "匹配 " : ""}{rows.length} 行</small>
      {!!selected.size && <button type="button" onClick={()=>{reviewOnly(!review);turn(0);}}>
        {review ? "返回列表" : "只看已选"}
      </button>}
      {!!selected.size && <button type="button" disabled={!!busy} onClick={()=>{select(new Set());reviewOnly(false);turn(0);}}>清空所选</button>}
    </div>
    <div className="rf-scroll" ref={scroll}>
      {!rows.length && <p>{filter ? "没有匹配的行。" : "没有可引用的文字。"}</p>}
      {rows.slice(page*size,(page+1)*size).map(i=><label key={i} className="rf-line">
        <input type="checkbox" aria-label={"选择第 "+(i+1)+" 行"} disabled={!!busy} checked={selected.has(i)}
          onChange={event=>{
            const next=new Set(selected);
            if (event.target.checked) next.add(i); else next.delete(i);
            if (review && !next.size) {reviewOnly(false);turn(0);}
            else if (review && page*size>=next.size) turn(page-1);
            select(next);
          }}/>
        <small>{i+1}</small><span dir="auto">{lines[i] || <small>空行</small>}</span>
      </label>)}
    </div>
    {pages>1 && <div className="rf-bar">
      <button type="button" disabled={!page} onClick={()=>turn(page-1)}>上一页</button>
      <small>{page+1} / {pages}</small>
      <button type="button" disabled={page+1===pages} onClick={()=>turn(page+1)}>下一页</button>
    </div>}
    <p role="status">{busy || notice || summary || "按原行号引用，附文件名和完整 SHA-256 指纹。"}</p>
    <p>只放入草稿，不确认取回。{room.kind!=="direct" && "发送后本话题可见。"}请核对选段和收件人。</p>
    <div className="rf-bar">
      <button type="button" onClick={back}>返回收件箱</button>
      <button type="button" className="rf-primary" disabled={!ok || !!busy} onClick={()=>take(selected)}>放入草稿</button>
    </div>
  </section>;
}
