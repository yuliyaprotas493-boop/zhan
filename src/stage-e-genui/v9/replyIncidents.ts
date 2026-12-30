export const decisions={checked:"本人已查明",stopped:"已知停止",no_retry:"无需重试"};
export type Decision=keyof typeof decisions;
export const modes={roundtrip:"转交并回传",brief:"分工汇总",relay:"依次接力",ask:"单独回复",named:"点名回复",each:"分别回复"};
export type Incident={
  job:number; room:string; turn:number; actor:string; name:string; mode:keyof typeof modes;
  lead:boolean; state:"unknown"|"cancelled"; registered:number; finished:number|null;
  proof:string|null; n:number|null; decision:Decision|null; at:number|null;
};
type Scope={room:string;compressionPending:boolean;lead:string|null;tasks:number;assigned:number;meter:{turn:number;used:number;window:number}|null;
  reason:string;progress:string};
export type Query={room?:string;actor?:string;history:boolean;before?:number};
export type IncidentPage={
  session:string;rows:Incident[];pending:number;settled:number;history:boolean;scope:Scope|null;next:number|null;
};

function check(ok:unknown):asserts ok {
  if (!ok) throw Error("中断记录已变化，请刷新后再核对。");
}
const nat=(n:number)=>Number.isSafeInteger(n) && n>=0;
const pos=(n:number)=>nat(n) && n>0;
const text=(v:unknown)=>typeof v==="string" && !!v;
const valid=(r:Incident,d:Decision)=>d==="no_retry" || d===(r.state==="unknown" ? "checked" : "stopped");

function checkRow(r:Incident,history:boolean) {
  check(pos(r?.job) && text(r.room) && text(r.actor) && pos(r.turn) && text(r.name) &&
    (r.state==="unknown" || r.state==="cancelled") && Object.hasOwn(modes,r.mode) &&
    typeof r.lead==="boolean" && pos(r.registered) && (r.finished===null || pos(r.finished)));
  if (history) check(r.proof===null && pos(r.n) && pos(r.at) && valid(r,r.decision));
  else check(r.n===null && r.decision===null && r.at===null && typeof r.proof==="string" && /^[a-f0-9]{64}$/.test(r.proof));
}

export function readIncidents(raw:unknown,q:Query,prior?:IncidentPage):IncidentPage {
  const p=raw as IncidentPage & {version:number;actionAllowed:boolean};
  check(p?.version===1 && p.actionAllowed===false && text(p.session) && nat(p.pending) && nat(p.settled) &&
    p.history===q.history && Array.isArray(p.rows) && p.rows.length<=20 && !!p.scope===!!q.room);
  if (prior) check(prior.session===p.session && prior.next===q.before && prior.history===q.history &&
    prior.pending===p.pending && prior.settled===p.settled);
  if (p.scope) {
    const {lead,tasks,assigned,meter,reason,progress}=p.scope;
    check(p.scope.room===q.room && typeof p.scope.compressionPending==="boolean" &&
      (!p.scope.compressionPending || meter!==null) && (lead===null || text(lead)) && nat(tasks) && nat(assigned) && assigned<=tasks &&
      typeof progress==="string" && typeof reason==="string" &&
      (meter===null ? reason : pos(meter.turn) && pos(meter.used) && pos(meter.window) && meter.used<=meter.window));
  }
  let cursor=q.before ?? Number.MAX_SAFE_INTEGER;
  for (const row of p.rows) {
    checkRow(row,p.history);
    const n=p.history ? row.n : row.job;
    check(n<cursor && (!q.room || row.room===q.room) && (!q.actor || row.actor===q.actor));
    cursor=n;
  }
  const rows=[...(prior?.rows ?? []),...p.rows];
  const total=p.history ? p.settled : p.pending;
  check(new Set(rows.map(r=>r.job)).size===rows.length &&
    (p.next===null ? total===rows.length : p.rows.length && rows.length<total && p.next===cursor));
  return {...p,rows};
}

export function decisionRequest(page:IncidentPage,row:Incident,decision:Decision) {
  checkRow(row,false);
  check(!page.history && page.rows.includes(row) && valid(row,decision));
  return {op:"settle",room:row.room,job:row.job,session:page.session,proof:row.proof,decision};
}

export function verifyDecision(raw:unknown,page:IncidentPage,original:Incident,choice:Decision) {
  const p=raw as {version:number;actionAllowed:boolean;session:string;row:Incident};
  check(p?.version===1 && p.actionAllowed===false && p.session===page.session);
  checkRow(p.row,true);
  check(p.row.decision===choice &&
    (["job","room","turn","actor","name","mode","lead","state","registered","finished"] as const).every(k=>p.row[k]===original[k]));
}
