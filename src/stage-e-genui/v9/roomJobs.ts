import type {Room} from "./conversationClient";

export const stateNames={running:"回复中",queued:"排队",answered:"已回复",unknown:"结果待核",cancelled:"已取消"};
export type State=keyof typeof stateNames;
export const stateKeys=Object.keys(stateNames) as State[];
export const modeNames={roundtrip:"转交并回传",ask:"单独回复",named:"点名分答",each:"分别回复",relay:"依次接力",brief:"负责人汇总"};
export type JobQuery={room?:string;state?:State;before?:number};
type Member={job:number;actor:string;name:string;state:State;finished:number|null;after:number[]};
type Round={room:string;turn:number;at:number;mode:keyof typeof modeNames;quoted:number|null;members:Member[]};
export type JobPage={version:1;actionAllowed:false;room:string|null;state:State|null;
  counts:Record<State,number>;rows:Round[];next:number|null};

function check(value:unknown):asserts value {
  if (!value) throw new Error("分工记录有变化，请刷新后再看。");
}
const valid=(n:number)=>Number.isSafeInteger(n) && n>0;

export function readJobs(raw:unknown,query:JobQuery,rooms:Pick<Room,"id"|"revision"|"people"|"goal">[]):JobPage {
  const page=raw as JobPage;
  check(page?.version===1 && page.actionAllowed===false && page.room===(query.room??null) &&
    page.state===(query.state??null) && page.counts && Array.isArray(page.rows) && page.rows.length<=16);
  const remaining={...page.counts};
  check(Object.keys(remaining).length===stateKeys.length &&
    stateKeys.every(k=>Number.isSafeInteger(remaining[k]) && remaining[k]>=0));
  const topics=new Map(rooms.filter(r=>r.goal==null).map(r=>[r.id,r]));
  const turns=new Set<string>();
  let before=query.before??Number.MAX_SAFE_INTEGER;
  for (const row of page.rows) {
    const room=topics.get(row.room);
    const id=row.room+"/"+row.turn;
    check(room && !turns.has(id) && (!query.room || row.room===query.room) &&
      valid(row.turn) && row.turn<=room.revision && valid(row.at) &&
      (row.quoted===null || valid(row.quoted) && row.quoted<row.turn) &&
      typeof row.mode==="string" && Object.hasOwn(modeNames,row.mode) &&
      Array.isArray(row.members) && row.members.length>0 && row.members.length<=room.people.length &&
      (row.mode!=="roundtrip" || row.members.length===2) && (row.mode!=="ask" || row.members.length===1) && (row.mode!=="brief" || row.members.length>=2));
    turns.add(id);
    const actors=new Set<string>();
    const jobs:number[]=[];
    for (const item of row.members) {
      const prior=row.mode==="roundtrip" || row.mode==="relay" || row.mode==="brief" && item===row.members.at(-1) ? jobs : [];
      check(valid(item.job) && item.job<before && (!jobs.length || jobs[jobs.length-1]<item.job) &&
        room.people.includes(item.actor) && !actors.has(item.actor) && typeof item.name==="string" && !!item.name.trim() &&
        typeof item.state==="string" && Object.hasOwn(stateNames,item.state) && --remaining[item.state]>=0 &&
        (item.state==="queued" || item.state==="running" ? item.finished===null : valid(item.finished!)) &&
        Array.isArray(item.after) && item.after.length===prior.length && item.after.every((n,i)=>n===prior[i]));
      actors.add(item.actor);
      jobs.push(item.job);
    }
    check(!query.state || row.members.some(m=>m.state===query.state));
    before=jobs[0];
  }
  check(page.next===null || page.rows.length===16 && page.next===page.rows.at(-1)?.members.at(-1)?.job);
  return page;
}
