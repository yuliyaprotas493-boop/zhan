import { useState } from "react";
import { BotMark, Icon, shortName } from "./BotMark";
import { available } from "./conversationClient";
import type { MuseV9Model } from "./shellModel";
import "./styles/workDiscussion.css";

export function WorkDiscussion({m,goal}:{m:MuseV9Model;goal:string}) {
  const o = m.org;
  const [actor,choose] = useState("");
  const [banner,show] = useState("");
  const options = o.bots.filter(available);
  const selection = options.find(p => p.id === actor) ?? options[0];
  if (!selection || !o.enabled || !m.development || m.view?.id !== goal) return null;
  const guest = selection.id;
  const existing = o.rooms.find(r => r.goal === goal && r.people[0] === guest);
  const title = "讨论本单";
  const discuss = async (button:HTMLButtonElement) => {
    const protectedDraft = () => button.closest(".focus-sheet")?.querySelector("[data-protect-draft]");
    if (protectedDraft()) {show("请先处理正在编辑的内容。");return;}
    show("");
    const room = await o.reserveRoom({goal,actor:guest});
    if (!button.isConnected || !room || protectedDraft()) return;
    o.select(room);
    m.setSheetTarget(null);
    m.enterAiBook(m.space);
  };
  return <footer className="work-conversation" aria-label="工单对话">
    {banner || o.error ? <small role="status">{banner || o.error}</small> : null}
    <div>
      <BotMark person={selection} chief={selection.id===o.bots[0]?.id} size={32}/>
      <select aria-label="本单讨论对象" value={guest} disabled={o.busy}
        onChange={e=>choose(e.target.value)}>
        {options.map(b => <option key={b.id} value={b.id}>{shortName(b)}</option>)}
      </select>
      <button type="button" aria-label={title} disabled={o.busy}
        onClick={e => void discuss(e.currentTarget)}>
        <span>{existing?.preview || (o.usage?.model ? "和"+shortName(selection)+"讨论本单…" : "为这张工单记一笔…")}</span>
        <b>{title}</b><Icon name="chevron" size={14}/>
      </button>
    </div>
  </footer>;
}

export function WorkReference({m}:{m:MuseV9Model}) {
  const o = m.org;
  const goal = o.saved?.goal;
  const item = goal && m.tasks.find(t => t.remoteId === goal);
  if (!goal || !item) return null;
  const text = m.view?.id === goal ? m.view.text : "";
  const titles = o.draft.titles ?? [];
  return <div className="room-work-ref">
    <button type="button" aria-label="回到工单" onClick={() => {
      m.setSpace("tasks");
      m.setSheetTarget({kind:"task",id:item.id});
      m.setMode("sheet");
      if (m.view?.id !== goal) void m.openGoal(goal);
    }}><Icon name="back" size={16}/><bdi>{item.title}</bdi></button>
    {text && !titles.includes(text) && <button type="button" disabled={o.busy || !!o.pending} onClick={() => {
      if (Array.from([...titles,text,o.draft.text ?? ""].join(" ")).length+2*(titles.length+1)>1200) {
        o.setError("工单内容较长，请从详情复制需要的部分。");
        return;
      }
      o.edit({titles:[...titles,text]});
    }}>引用原话</button>}
  </div>;
}
