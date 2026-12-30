export const auditKinds={
  work:"派活与回复", handoff:"转交与交接", authorization:"模型授权",
  approval:"本机审批", context:"上下文整理", incident:"中断处置", channel:"旧频道审批与处置",
  inspection:"巡检变化", routine:"本机例程", memory:"记忆与偏好",
};
export const sourceTypes={journal:"追加记录",result:"结果记录",snapshot:"滚动快照",
  inbox:"审批收件箱",session:"本次运行的巡检记录"};
export type AuditKind=keyof typeof auditKinds;
export type Cursor=[number,number,number];
export type AuditRow={
  at:number; cursor:Cursor; kind:AuditKind; title:string; detail:string; by:"owner"|"system";
  source:keyof typeof sourceTypes; actor:string|null; others:string[]; room:string|null;
  turn:number|null; topic:string|null;
};
export type Filters={kind:AuditKind|""; actor:string; date:string};
type Query={kind?:AuditKind;actor?:string;start?:number;end?:number;before?:Cursor};
type Page={rows:AuditRow[];partial:boolean;legacy:boolean;inbox?:boolean;next:Cursor|null};
const positive=(n:unknown)=>Number.isSafeInteger(n) && (n as number)>0;
const member=(id:unknown)=>typeof id==="string" && /^mem_[0-9a-f]{24}([0-9a-f]{8})?$/.test(id);
function check(ok:unknown):asserts ok {
  if (!ok) throw Error("审计记录未核对，请刷新后查看。");
}
function cursor(c:Cursor) {
  return Array.isArray(c) && c.length===3 && c.every(positive);
}
function earlier(a:Cursor,b:Cursor) {
  return a[0]<b[0] || a[0]===b[0] && (a[1]<b[1] || a[1]===b[1] && a[2]<b[2]);
}
export function auditQuery(filters:Filters,before?:Cursor) {
  const query:Query={};
  if (filters.actor) {check(member(filters.actor));query.actor=filters.actor;}
  if (filters.kind) {check(Object.hasOwn(auditKinds,filters.kind));query.kind=filters.kind;}
  if (filters.date) {
    check(/^\d{4}-\d\d-\d\d$/.test(filters.date));
    const day=new Date(filters.date+"T00:00:00");
    check(+day>=0 && day.getDate()===Number(filters.date.slice(-2)));
    query.start=+day;
    day.setDate(day.getDate()+1);
    query.end=+day;
  }
  if (before) {check(cursor(before));query.before=before;}
  return query;
}
export function readAudit(raw:unknown,query:Query):Page {
  const p=raw as Page & {version:number;actionAllowed:boolean};
  check(p?.version===1 && p.actionAllowed===false && typeof p.partial==="boolean" && typeof p.legacy==="boolean"
    && (p.inbox===undefined || typeof p.inbox==="boolean")
    && Array.isArray(p.rows) && p.rows.length<=24);
  let prior=query.before;
  for (const r of p.rows) {
    check(cursor(r?.cursor) && r.cursor[0]===r.at && r.at<8.64e15 && (!prior || earlier(r.cursor,prior)) &&
      r.at>=(query.start??0) && r.at<(query.end??Number.MAX_SAFE_INTEGER) &&
      (r.by==="owner" || r.by==="system") && Object.hasOwn(auditKinds,r.kind) && Object.hasOwn(sourceTypes,r.source) &&
      (!query.kind || query.kind===r.kind) && (r.kind!=="channel" || p.legacy) &&
      typeof r.title==="string" && r.title && typeof r.detail==="string" && r.title.length<=80 && r.detail.length<=200);
    check((r.actor===null || member(r.actor)) && Array.isArray(r.others) && r.others.every(member) &&
      !r.others.includes(r.actor!) && new Set(r.others).size===r.others.length &&
      (!query.actor || r.actor===query.actor || r.others.includes(query.actor)) &&
      (r.room===null || typeof r.room==="string" && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(r.room)) &&
      (r.turn===null || r.room && positive(r.turn)) && (r.topic===null || /^d-[0-9a-f]{24}$/.test(r.topic)));
    check((r.kind==="approval")===(r.source==="inbox") && (r.kind==="inspection")===(r.source==="session"));
    if (r.kind==="approval" || r.kind==="inspection" || r.kind==="authorization" || r.kind==="channel") {
      check(r.actor===null && !r.others.length && r.room===null && r.topic===null);
    }
    if (r.kind==="approval") check(p.inbox && [14,15,16].includes(r.cursor[1]) &&
      r.by===(r.cursor[1]===15 ? "owner" : "system"));
    if (r.kind==="inspection") check(r.cursor[1]===17 && r.by==="system");
    prior=r.cursor;
  }
  check(p.next===null || cursor(p.next) && !!p.rows.length && p.next.join()===prior?.join());
  return p;
}
