import { useMemo } from "react";
import { MAIN_LOOK, characterStandaloneSvg, lookOf } from "../../dsbot/characters.js";
import type { Member } from "./membersClient";

export function shortName(person?:Member) {
  return person?.name.split("（")[0] ?? "成员";
}

// The original DS Bot artwork and assignment. Names only select a bundled drawing.
export function BotMark({person, chief, size=46}:{person?:Member; chief?:boolean; size?:number}) {
  const src = useMemo(() => {
    const look = chief ? MAIN_LOOK : lookOf({id:person?.name});
    return "data:image/svg+xml;charset=utf-8,"+encodeURIComponent(characterStandaloneSvg(look.shape,look.color,{size:64}));
  },[person?.name,chief]);
  return <span aria-hidden="true" className="org-avatar" style={{width:size,height:size,borderRadius:Math.round(size*.3)}}>
    <img src={src} alt="" width={Math.round(size*.83)} height={Math.round(size*.83)} draggable={false}/>
  </span>;
}

// A swarm represents a job, not a new permanent member.
export function SwarmMark({size=42}:{size?:number}) {
  return <svg className="org-swarm-mark" aria-hidden="true" width={size} height={size}
    viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth={2.6} strokeLinejoin="round">
    <path d="M24 3l9 5.2v10.4l-9 5.2-9-5.2V8.2z M15 18.6l-9 5.2v10.4l9 5.2 9-5.2V23.8 M33 18.6l9 5.2v10.4l-9 5.2-9-5.2"/>
  </svg>;
}

export function TeamMark({people, bots}:{people:string[]; bots:Member[]}) {
  return <span className="org-team" aria-hidden="true">{people.slice(0,4).map(id =>
    <BotMark key={id} person={bots.find(p => p.id === id)} chief={id === bots[0]?.id} size={21} />)}</span>;
}

const paths = {
  search:"M20 20l-4.2-4.2 M18 10.6a7.4 7.4 0 1 1-14.8 0 7.4 7.4 0 0 1 14.8 0",
  write:"M13 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-7 M9 15l1-4 8.4-8.4a1.6 1.6 0 0 1 2.3 0l.7.7a1.6 1.6 0 0 1 0 2.3L13 14l-4 1Z",
  plus:"M5 12h14 M12 5v14",
  back:"M14 5l-7 7 7 7",
  chevron:"M10 6l6 6-6 6",
  history:"M3 5h18 M3 12h14 M3 19h10",
  send:"M12 20V4 M5.5 10.5 12 4l6.5 6.5",
  stop:"M6 6h12v12H6z",
  group:"M14 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M2 20a8 6 0 0 1 16 0 M17 4a4 4 0 0 1 0 8 M19 15a6 6 0 0 1 3 5",
  tool:"M2 5h12m5 0h3M2 12h3m5 0h12M2 19h12m5 0h3M19 5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0M10 12a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0M19 19a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0",
  check:"M4 12l5 5L20 6",
  attach:"M8 12.5 15 5.5a3 3 0 1 1 4 4L10.5 18a5 5 0 0 1-7-7L12 2.5 M7 14l8-8",
};
export function Icon({name,size=19}:{name:keyof typeof paths;size?:number}) {
  return <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>;
}
