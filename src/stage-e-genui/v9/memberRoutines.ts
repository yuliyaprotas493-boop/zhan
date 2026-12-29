import type {MembersClient} from "./membersClient";

export const titles = {todos:"分给我的未结待办",review:"待核实与中断回复",lead:"负责的话题与分工"};
export const kinds = Object.keys(titles) as Kind[];
export type Kind = keyof typeof titles;
export type Schedule = {type:"daily";time:string}|{type:"weekly";time:string;day:number}|{type:"interval";hours:number};
type Run = {at:number; due:number|null; skipped:number; total:number; lines:string[]};
type Item = {schedule:Schedule|null;next:number|null;stamp:string;history:Run[]};
export type Routines = {version:1;actionAllowed:false;actor:string;active:boolean;unavailable:boolean;items:Record<Kind,Item>};
export type Change = {action:"save";schedule:Schedule}|{action:"enable"|"pause"|"run"};

const positive = (n:number) => Number.isSafeInteger(n) && n>0;
function valid(s:Schedule) {
  if (s.type==="interval") return positive(s.hours) && s.hours<=168;
  return (s.type==="daily" || s.type==="weekly" && positive(s.day) && s.day<=7)
    && /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(s.time);
}
export async function routines(client:MembersClient,actor:string,change?:Change & {kind:Kind;stamp:string}) {
  const r = await client.rooms.readTool("routines",change ? {actor,...change,requestId:crypto.randomUUID()} : {actor}) as Routines;
  if (r?.version!==1 || r.actionAllowed!==false || r.actor!==actor ||
      typeof r.active!=="boolean" || typeof r.unavailable!=="boolean" ||
      !kinds.every(k=>{
        const item = r.items?.[k];
        return item && /^[a-f0-9]{64}$/.test(item.stamp) &&
          (item.schedule===null ? item.next===null : valid(item.schedule)) &&
          (item.next===null || positive(item.next)) && Array.isArray(item.history) && item.history.length<=10 &&
          item.history.every(h=>h && positive(h.at) && (h.due===null || positive(h.due)) &&
            (h.skipped===0 || positive(h.skipped)) && (h.total===0 || positive(h.total)) &&
            Array.isArray(h.lines) && h.lines.length===Math.min(h.total,10) && h.lines.every(s=>typeof s==="string"));
      })) throw Error("例程记录不完整。");
  return r;
}
