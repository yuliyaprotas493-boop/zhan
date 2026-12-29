import type { Topic, Room } from "./conversationClient";
import type { Member } from "./membersClient";

// Only the leading mention run is routing syntax. Keep every character until
// the owner chooses recipients, including unknown names and full-width marks.
export function mentionPrefix(room:Pick<Topic,"kind">|undefined, text:string) {
  if (!room || room.kind==="direct") return;
  const re = /[＠@]([^\s,，:：、。＠@]*)[\s,，:：、]*/uy;
  const tokens:{key:string; start:number; end:number}[]=[];
  let end=0;
  while (tokens.length<=6) {
    const match=re.exec(text);
    if (!match) break;
    tokens.push({key:match[1],start:end,end:end+match[1].length+1});
    end=re.lastIndex;
  }
  if (tokens.length) return {raw:text.slice(0,end),tokens};
}

export type Mention = NonNullable<ReturnType<typeof mentionPrefix>>;
export function recipients(mention:Mention, candidates:Member[]) {
  const chosen:Member[]=[];
  for (const token of mention.tokens) {
    const q=token.key.toLowerCase();
    const options=candidates.filter(p=>p.name.toLowerCase().includes(q));
    if (mention.tokens.length===1) return {token,options};
    const exact=options.filter(p=>p.name.toLowerCase().split("（")[0]===q);
    const matches=exact.length ? exact : options;
    if (!q || matches.length!==1) return {token,options:matches};
    if (!chosen.some(p=>p.id===matches[0].id)) chosen.push(matches[0]);
  }
  return {chosen};
}

// The stored participant order is part of the historical room identity.
// A new team starts with the current lead, even after a handoff.
export function teamOrder(room:Pick<Topic,"people"> & {lead?:string}) {
  const lead=room.lead;
  return lead && room.people.includes(lead) ? [lead,...room.people.filter(id=>id!==lead)] : [...room.people];
}

// An assignment is one pending reply. A member can have one underway
// and another waiting in a different room. Neither implies an appointment.
export function activeReplies<T extends Pick<Room,"jobs">>(rooms:T[]) {
  const rows:{room:T;actor:string;state:"queued"|"running"}[]=[];
  for (const room of rooms) for (const {actor,state} of room.jobs) {
    if (state==="running" || state==="queued") rows.push({room,actor,state});
  }
  return rows.sort((a,b)=>Number(b.state==="running")-Number(a.state==="running"));
}

export function replyProgress(jobs:Room["jobs"],bots:Member[]) {
  const running=jobs.find(job=>job.state==="running");
  const first=running && bots.find(b=>b.id===running.actor)?.name.split("（")[0];
  const state=running ? (first ? first+" " : "")+"正在回复" : "正在排队";
  return jobs.length>1 ? state+" · 已回 "+jobs.filter(j=>j.state==="answered").length+"/"+jobs.length : state;
}
