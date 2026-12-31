import {useRef, useState, type ReactNode} from "react";

export function ReviewStrip({label,pages}:{label:string;pages:{title:string;body:ReactNode}[]}) {
  const track=useRef<HTMLDivElement>(null);
  const [at,setAt]=useState(0);
  return <details className="v9-fold review-strip" data-no-turn=""
    onTouchStart={e=>e.stopPropagation()} onTouchEnd={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()}>
    <summary>{label}</summary>
    <div>
      <select aria-label={label} value={Math.min(at,pages.length-1)} onChange={e=>{
        const el=track.current;
        if(el) el.scrollLeft=el.clientWidth*Number(e.target.value);
      }}>
        {pages.map((page,i)=><option value={i} key={i}>{i+1}/{pages.length}　{page.title}</option>)}
      </select>
      <div className="review-track" ref={track} onScroll={e=>{
        const el=e.currentTarget;
        if(el.clientWidth) setAt(Math.max(0,Math.round(el.scrollLeft/el.clientWidth)));
      }}>
        {pages.map((page,i)=><section aria-label={page.title} key={i}>{page.body}</section>)}
      </div>
    </div>
  </details>;
}
