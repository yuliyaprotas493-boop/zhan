import type {Member} from "./membersClient";
import type {Quote,Topic,Turn} from "./conversationClient";

export type Delivery = {
  turn:number; actor:string; name:string; at:number|null; preview:string|null; clipped:boolean;
};
export type Respondent = {
  actor:string; name:string; state:"queued"|"running"|"answered"|"cancelled"|"unknown";
  purpose:string; assignment:string|null; at:number|null; received:number|null; links:Delivery[];
};
export type Exchange = {
  turn:number; at:number; mode:"ask"|"named"|"each"|"relay"|"brief"; question:string;
  clipped:boolean; members:Respondent[];
};
export type HandoffPage={room:string; rows:Exchange[]; next:number|null};
type MemberRow = Pick<Respondent,"actor"|"name"|"state"|"at"|"received"> & {
  job:number; room:string; turn:number; started:number;
  links:Pick<Delivery,"actor"|"name"|"turn"|"at">[];
};
type LocalTopic=Topic & {goal?:string|null;alias?:string};
export type MemberPage={actor:string; rows:MemberRow[]; next:number|null};

export function handoffOrder(people:string[],lead:string,mode:"relay"|"brief") {
  if (people.length<2 || !people.includes(lead) || people.length!==new Set(people).size) return [];
  const rest=people.filter(id=>id!==lead);
  return mode==="relay"?[lead,...rest]:[...rest,lead];
}
export function recipients(room:Topic,source:Quote,turns:Turn[],bots:Member[]) {
  if (room.kind==="direct" || !room.people.includes(source.actor)) return [];
  const match=turns.find(t=>t.id===source.turn)?.replies.find(r=>r.actor===source.actor);
  if (match?.state!=="answered" || !match.text || match.name!==source.name || match.text!==source.text) return [];
  return room.people.flatMap(id=>{
    const p=bots.find(b=>b.id===id);
    return p && id!==source.actor && ["active","candidate"].includes(p.status)?[p]:[];
  });
}
export function draftFor(source:Quote,to:string,choices:Member[],hasText:boolean) {
  if (source.actor===to || !choices.some(p=>p.id===to)) return;
  return {mode:"ask" as const,to,quote:source,follow:undefined,named:undefined,
    ...(hasText?{}:{text:"请接着这条意见，给出具体做法和需要留意的问题。"})};
}

function check(valid:unknown):asserts valid {
  if (!valid) throw Error("转交记录未核对，请刷新后再试。");
}
const positive=(v:unknown)=>Number.isSafeInteger(v) && (v as number)>0;
const word=(v:unknown)=>typeof v==="string" && !!v;
export function readHandoffs(raw:unknown,room:Topic,before=Number.MAX_SAFE_INTEGER):HandoffPage {
  const page=raw as HandoffPage & {version:number;actionAllowed:boolean};
  check(page?.version===1 && page.actionAllowed===false && page.room===room.id &&
    Array.isArray(page.rows) && page.rows.length<=10 && room.kind!=="direct");
  let prior=before;
  for (const row of page.rows) {
    check(positive(row?.turn) && row.turn<prior && positive(row.at) && word(row.question) &&
      ["ask","named","each","relay","brief"].includes(row.mode) && typeof row.clipped==="boolean" &&
      Array.isArray(row.members) && row.members.length>0);
    const people=row.members.map(p=>p.actor);
    check(new Set(people).size===people.length && people.every(id=>room.people.includes(id)));
    if (row.mode==="brief" && room.kind==="group") check(people.length>=2 && people.length<=3);
    else if (row.mode==="brief" || row.mode==="relay") check(people.length===room.people.length &&
      room.kind===(row.mode==="brief"?"swarm":"group"));
    row.members.forEach((p,i)=>{
      check(word(p.name) && typeof p.purpose==="string" && (p.assignment===null || word(p.assignment)) &&
        ["answered","queued","running","unknown","cancelled"].includes(p.state) &&
        (p.at===null || positive(p.at)) && Array.isArray(p.links));
      const same=row.mode==="relay" || row.mode==="brief" && i===people.length-1 ? i : 0;
      check(p.links.length>=same && p.links.length<=same+1);
      if (p.received!==null) check(positive(p.received) && p.received>=row.at && p.state==="answered" &&
        p.at!==null && p.at>=p.received && p.links.length>0);
      p.links.forEach((l,j)=>{
        check(room.people.includes(l.actor) && l.actor!==p.actor && word(l.name) && positive(l.turn) &&
          typeof l.clipped==="boolean" && (l.at===null ? l.preview===null : positive(l.at) && word(l.preview)));
        if (j<same) {
          const src=row.members[j];
          check(l.turn===row.turn && l.actor===src.actor && l.name===src.name &&
            l.at===(src.state==="answered"?src.at:null));
        } else check(l.turn<row.turn);
        if (p.received!==null) check(l.at!==null && l.at<=p.received);
      });
    });
    prior=row.turn;
  }
  check(page.next===null || positive(page.next) && page.next===prior && page.rows.length>0);
  return page;
}

export const confirmed=(row:Exchange)=>row.members.reduce((n,p)=>n+(p.received===null?0:p.links.length),0);
export function handoffName(room:Topic,p:{actor:string;name:string}) {
  const i=room.people.indexOf(p.actor);
  check(i>=0);
  return p.name+"（话题第 "+(i+1)+" 位）";
}

export function handoffTitle(room:LocalTopic,actor:string,rooms:LocalTopic[]) {
  const title=room.alias || room.title;
  const ids=rooms.filter(r=>r.kind===room.kind && r.goal==null && r.people.includes(actor) &&
    (r.alias || r.title)===title).map(r=>r.id).sort();
  const n=ids.indexOf(room.id);
  check(n>=0 && room.kind!=="direct");
  return (room.kind==="group"?"群聊":"蜂群")+" · "+title+
    (ids.length>1?"（同名话题 "+(n+1)+"/"+ids.length+"）":"");
}

export function readMemberHandoffs(raw:unknown,actor:string,rooms:LocalTopic[],
                                    before=Number.MAX_SAFE_INTEGER):MemberPage {
  const page=raw as MemberPage & {version:number;actionAllowed:boolean};
  check(page?.version===1 && page.actionAllowed===false && word(actor) && actor!=="me" && page.actor===actor &&
    Array.isArray(page.rows) && page.rows.length<=10);
  let prior=before;
  for (const row of page.rows) {
    const room=rooms.find(r=>r.id===row?.room);
    check(room && (room.kind==="group" || room.kind==="swarm") && room.goal==null &&
      positive(row.job) && row.job<prior && positive(row.turn) && row.turn<=room.revision &&
      positive(row.started) && room.people.includes(row.actor) && word(row.name) &&
      ["answered","queued","running","unknown","cancelled"].includes(row.state) &&
      (row.at===null || positive(row.at)) && Array.isArray(row.links) &&
      row.links.length>0 && row.links.length<=room.people.length);
    if (row.received!==null) check(row.state==="answered" && positive(row.received) &&
      row.started<=row.received && row.at!==null && row.received<=row.at);
    const seen=new Set<string>();
    for (const link of row.links) {
      check(room.people.includes(link.actor) && link.actor!==row.actor && word(link.name) &&
        (link.actor===actor || row.actor===actor) && positive(link.turn) && link.turn<=row.turn &&
        (link.at===null || positive(link.at)) &&
        (row.received===null || link.at!==null && link.at<=row.received));
      const key=link.turn+"-"+link.actor;
      check(!seen.has(key));
      seen.add(key);
    }
    prior=row.job;
  }
  // A scan may pass only unrelated jobs. Its cursor still moves backwards.
  check(page.next===null || positive(page.next) && page.next<before && page.next<=prior);
  return page;
}

export function destination(p:Respondent|MemberRow) {
  switch (p.state) {
    case "cancelled":return "已取消，未取得回复";
    case "unknown":return "回复未确认，无法核实是否送达";
    case "queued":return p.links.some(l=>l.at===null)?"等待前面的意见":"正在排队";
    case "running":return "正在处理，等待完整回执";
    case "answered":return p.received!==null?"已核对原文并收到回复":p.links.length?"已有回复，缺少可核对的转交凭证":"已回复";
  }
}
