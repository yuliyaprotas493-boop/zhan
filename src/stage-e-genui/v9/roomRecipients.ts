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

const specialization:[RegExp, RegExp][] = [
  [/元|钱|算力|费用|预算|成本|报价|盈利|定价|收入|单价/,/财政|账本/],
  [/客户|沟通|家人|日常|交流|客服/,/用户沟通/],
  [/体验|设计|按钮|视觉|界面|前端|交互/,/界面施工/],
  [/审查|争议|风险|合规|漏洞|反例|质疑|验收/,/独立审查/],
  [/研究|调研|技术|实验|攻关/,/核心攻坚/],
  [/文案|写作|文档|知识|宣传|海报|资料|文字|公告/,/文案/],
  [/代码|接口|工程|后端|部署/,/工程建设/],
  [/招聘|人才|人员|培训/,/人才名册/],
  [/计划|任务|拆解|排期|安排/,/任务拆解/],
];

function matching(people:Member[], text:string) {
  const ids=specialization.filter(([re])=>re.test(text))
    .map(([,purpose])=>people.find(p=>purpose.test(p.purpose))?.id);
  return Array.from(new Set(ids.filter((id):id is string=>!!id)));
}
export function suggested(people:Member[],text:string) {
  const select=(pattern:RegExp)=>people.find(p=>pattern.test(p.purpose))?.id;
  return Array.from(new Set([select(/全局决策/),...matching(people,text),select(/战略规划/),select(/独立审查/)]
    .filter((id):id is string=>!!id))).slice(0,3);
}

// A group keeps its own lead. Only members in this room can be assigned.
// Limit the local consultation to two advisers and the final lead.
export function groupAdvisers(ids:string[],lead:string,people:Member[],text:string) {
  const here=ids.flatMap(id=>people.filter(p=>p.id===id && ["active","candidate"].includes(p.status)));
  if (!here.some(p=>p.id===lead)) return [];
  const rest=here.filter(p=>p.id!==lead);
  const relevant=matching(rest,text);
  const general=rest.find(p=>/战略规划|任务拆解|独立审查/.test(p.purpose)) ?? rest[0];
  return relevant.length ? relevant.slice(0,2) : general ? [general.id] : [];
}
