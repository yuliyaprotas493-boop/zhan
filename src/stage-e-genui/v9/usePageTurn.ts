import {useRef, type TouchEvent} from "react";

// Only attach to new, horizontally pageable surfaces. Never capture the
// system edge, a text selection, a scrollable child, or a second finger.
export function usePageTurn(turn:(step:-1|1)=>void) {
  const origin=useRef<{x:number;y:number}|null>(null);
  const reset=()=>{origin.current=null;};
  function start(e:TouchEvent<HTMLElement>) {
    reset();
    if(e.touches.length!==1 || !(e.target instanceof Element) ||
       e.target.closest("input,textarea,select,[contenteditable=true],pre,table,[data-no-turn]")) return;
    const t=e.touches[0];
    if(t.clientX<26 || t.clientX>window.innerWidth-26) return;
    origin.current={x:t.clientX,y:t.clientY};
  }
  function move(e:TouchEvent<HTMLElement>) {
    const p=origin.current;
    if(!p)return;
    const t=e.touches[0];
    if(e.touches.length!==1 || Math.abs(t.clientY-p.y)>Math.max(10,Math.abs(t.clientX-p.x))) reset();
  }
  function end(e:TouchEvent<HTMLElement>) {
    const p=origin.current;
    reset();
    if(!p || e.touches.length || !e.changedTouches.length || window.getSelection()?.isCollapsed===false) return;
    const t=e.changedTouches[0], dx=t.clientX-p.x;
    if(Math.abs(dx)>Math.max(Math.min(84,e.currentTarget.clientWidth*.25),Math.abs(t.clientY-p.y)*1.5))
      turn(dx<0?1:-1);
  }
  return {onTouchStart:start,onTouchMove:move,onTouchEnd:end,onTouchCancel:reset};
}
