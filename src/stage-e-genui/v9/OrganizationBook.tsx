import { useLayoutEffect, useRef } from "react";
import { Conversation } from "./Conversation";
import { WritingPage, TracePage } from "./RoomPages";
import type { MuseV9Model } from "./shellModel";

export function OrganizationBook({m}:{m:MuseV9Model}) {
  const gesture = useRef<{x:number; y:number; left:number}|undefined>(undefined);
  const room = m.org.current;
  const close = () => {
    if (m.split) {
      m.forceBookPage(1);
      m.setMode("idle");
      m.scrollRef.current?.querySelector<HTMLButtonElement>(".org-contact.chosen .org-line")?.focus({preventScroll:true});
      return;
    }
    m.setMode("idle");
    m.setSpace(m.returnOrigin.space);
    requestAnimationFrame(() => m.scrollRef.current?.scrollTo(0,m.returnOrigin.scrollTop));
  };
  const point = (e:React.TouchEvent) => e.changedTouches[0] ?? e.touches[0];
  const names = ["创作","对话","脉络"];
  useLayoutEffect(() => {
    m.forceBookPage(1);
  }, [room?.id, m.forceBookPage]);
  // A focused avatar can make Chromium snap the obscured pager to an
  // adjacent page during the drawer transition. Keep the actual origin.
  const behindProfile=useRef<number | null>(null);
  useLayoutEffect(()=>{
    if(m.profileReturn) {
      behindProfile.current ??= m.bookPage;
    } else if(behindProfile.current!==null) {
      m.forceBookPage(behindProfile.current);
      behindProfile.current=null;
    }
  },[m.profileReturn,m.bookPage,m.forceBookPage]);
  return <section className="ai-book org-book" aria-label="对话空间" inert={m.profileReturn}>
    <div className="book-topbar" onDoubleClick={e => {if (e.target === e.currentTarget) close();}}
      onTouchStart={e => { const t = point(e); gesture.current = {x:t.clientX, y:t.clientY, left:-1}; }}
      onTouchEnd={e => {
        const start = gesture.current;
        gesture.current = undefined;
        if (!start) return;
        const t = point(e);
        if (t.clientY - start.y > Math.max(70,Math.abs(t.clientX-start.x))) close();
      }}>
      <div className="seg-control book-seg">{names.map((item,i) =>
        <button type="button" aria-pressed={m.bookPage === i} key={item}
          className={"seg-btn"+(m.bookPage === i ? " is-active" : "")}
          onClick={() => {m.bookUserSwipedRef.current = true; m.forceBookPage(i);}}>{item}</button>)}</div>
    </div>
    <div className="book-pager" ref={m.bookPagerRef} onTouchStart={e => {
      m.bookUserSwipedRef.current = true;
      const t = point(e);
      gesture.current = {x:t.clientX, y:t.clientY, left:m.bookPagerRef.current?.scrollLeft || 0};
    }} onTouchEnd={e => {
      const start = gesture.current;
      gesture.current = undefined;
      if (!start || start.left > 8) return;
      const t = point(e);
      if (t.clientX-start.x > Math.max(70,Math.abs(t.clientY-start.y))) close();
    }} onScroll={e => {
      const p = e.currentTarget;
      if (!m.profileReturn && p.clientWidth > 0) m.setBookPage(Math.max(0,Math.min(2,Math.round(p.scrollLeft/p.clientWidth))));
    }}>
      {names.map((name,i) => <div className="book-page" role="region" aria-label={name+"页"}
        key={name} inert={m.bookPage !== i}>
        {i === 0 ? <WritingPage key={room?.id} m={m} close={close}/> : i === 2 ? <TracePage key={room?.id} m={m} close={close}/> :
          <Conversation key={room?.id} m={m} close={close}/>}
      </div>)}
    </div>
  </section>;
}
