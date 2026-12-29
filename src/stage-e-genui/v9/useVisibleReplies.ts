import {useEffect, useRef, type RefObject} from "react";
import type {MuseV9Model} from "./shellModel";

// A list refresh, a hidden tab and a modal over the stream are not reading.
// Keep the marker until the actual answer is on screen for a moment.
export function useVisibleReplies(m:MuseV9Model,stream:RefObject<HTMLDivElement|null>,searching:boolean) {
  const o=m.org, room=o.current?.id;
  const seen=useRef(o.seen);
  seen.current=o.seen;
  const active=!!room && !searching && !o.panel && m.bookPage===1 && !m.activeShelf &&
    (m.mode==="ai_book" || (m.split && m.mode==="idle"));
  const pending=active ? o.turns.flatMap(t=>t.replies.filter(r=>r.unread && r.text).map(r=>r.job)).join(",") : "";
  useEffect(()=>{
    const root=stream.current;
    if (!root || !pending || !room || !("IntersectionObserver" in window)) return;
    const visible=new Set<Element>();
    let timer=0;
    let alive=true;
    const collect=()=>{
      if (!alive || document.hidden) return;
      const clip=root.getBoundingClientRect();
      const jobs:number[]=[];
      for (const el of visible) {
        const box=el.getBoundingClientRect();
        const start=Math.max(clip.top,box.top,0);
        const end=Math.min(clip.bottom,box.bottom,window.innerHeight);
        const x=box.left+box.width/2;
        if (end-start>=Math.min(24,box.height*0.8) &&
            el.contains(document.elementFromPoint(x,(start+end)/2))) jobs.push(Number(el.getAttribute("data-unread")));
      }
      if (jobs.length) void seen.current(room,jobs.slice(0,64)).catch(()=>{
        // Failed acknowledgements don't remove local markers. Check only
        // while the owner can still see the content.
        if (alive) timer=window.setTimeout(collect,12000);
      });
    };
    const schedule=()=>{
      clearTimeout(timer);
      if (!document.hidden && visible.size) timer=window.setTimeout(collect,720);
    };
    const observer=new IntersectionObserver(entries=>{
      for (const e of entries) {
        if (e.isIntersecting) visible.add(e.target);
        else visible.delete(e.target);
      }
      schedule();
    },{root});
    root.querySelectorAll("[data-unread]").forEach(node=>observer.observe(node));
    document.addEventListener("visibilitychange",schedule);
    root.addEventListener("scroll",schedule,{passive:true});
    window.addEventListener("resize",schedule);
    return ()=>{
      alive=false;
      clearTimeout(timer);
      observer.disconnect();
      root.removeEventListener("scroll",schedule);
      document.removeEventListener("visibilitychange",schedule);
      window.removeEventListener("resize",schedule);
    };
  },[room,pending,stream,o.pin?.turn]);
}
