import {phases} from "./orcaEvidence.ts";
import {checksum} from "./localGoals.ts";

export const lanes = {
  main:["主线","清点计划和未完成步骤"],
  research:["研究","核对独审人、退回与返工版本"],
  kernel:["内核","复算文本附件里的明确算式"],
  stream:["流式界面","梳理步骤依赖和接续顺序"],
  console:["工程控制台","检查交付材料与本人签收状态"],
  infra:["工具与通道","逐件校验附件字节、摘要与归属"],
};
export const laneStates = {
  new:"未委托",queued:"已排队",running:"已领取",paused:"已暂停",failed:"办理失败",
  timeout:"领取超时",interrupted:"领取中断",completed:"已交回",
};
export type Lane = keyof typeof lanes;
export type Action = "inspect"|"queue"|"pause"|"resume"|"run"|"runAll";
export type Report = {summary:string;details:string[];issues:string[];references:{label:string;digest:string}[]};
export type Coordinate = {source:"input"|"output";line:number;start:number;end:number;label:string;attention:boolean};
export type SourceText = {input:string[];output:string[]};
export type Row = {
  facts?:{summary:string;marks:Coordinate[]};
  key:Lane;task?:string;revision?:number;attempts:number;receivedAt?:number;finishedAt?:number;
  state:keyof typeof laneStates;report?:Report;receipt?:string;
};
type Envelope = {version:1;actionAllowed:false;liveDispatch:false};
export type Order = {id:string;snapshot:string;state:"ready"|"accepted";accepted:number|null};
export type Review = Envelope & {
  connected:true;mode:"mounted"|"copy"|"order";ownerOrder?:Order;snapshot:string;at:number;expires:number;seal:string;
  phase:keyof typeof phases;lanes:Row[];sourceDigests?:{input:string;output:string};
};
export type View = Review | Envelope & {connected:false};
const hash = (s?:string)=>typeof s==="string" && /^[0-9a-f]{64}$/.test(s);
const count = (n?:number):n is number=>typeof n==="number" && Number.isSafeInteger(n) && n>=0;
const line = (s:string)=>typeof s==="string" && s.length>0 && s.length<4096;
function check(ok:unknown):asserts ok {if (!ok) throw Error("六线回执与本次委托不一致。");}

function validateRow(row:Row, index:number) {
  check(row && row.key===Object.keys(lanes)[index] && Object.hasOwn(laneStates,row.state) && count(row.attempts));
  if (row.state==="new") check(!row.task && !row.revision && !row.attempts);
  else check(row.task==="t-000"+(index+1) && count(row.revision) && row.revision>0);
  check(row.attempts ? count(row.receivedAt) : row.receivedAt===undefined);
  if (row.state==="completed") {
    const r=row.report;
    check(r && hash(row.receipt) && count(row.receivedAt) && count(row.finishedAt) && row.finishedAt>=row.receivedAt);
    check(line(r.summary) && Array.isArray(r.details) && r.details.length<=4096 && r.details.every(line) &&
      Array.isArray(r.issues) && r.issues.length<=48 && r.issues.every(line) &&
      Array.isArray(r.references) && r.references.length<=2048 &&
      r.references.every(ref=>ref && line(ref.label) && hash(ref.digest)));
  } else check(row.receipt===undefined && row.finishedAt===undefined && row.report===undefined);
}

// A stale result can never become the next action's authority, even if the file name is identical.
export function readLanes(value:unknown, copyPin?:string, previous?:Review, order?:Order):View {
  const v=value as View;
  check(v?.version===1 && v.liveDispatch===false && v.actionAllowed===false && typeof v.connected==="boolean");
  if (!v.connected) {
    check(!copyPin && !previous && !order);
    return v;
  }
  check(hash(v.snapshot) && hash(v.seal) && count(v.at) && count(v.expires) && v.at<=Date.now() && Date.now()<v.expires &&
    Object.hasOwn(phases,v.phase) && Array.isArray(v.lanes) && v.lanes.length===6);
  if (order) {
    check(!copyPin && v.mode==="order" && v.phase==="waiting_user_acceptance" &&
      v.ownerOrder?.id===order.id && v.ownerOrder.state===order.state && v.ownerOrder.accepted===order.accepted &&
      v.ownerOrder.snapshot===order.snapshot && v.snapshot===order.snapshot &&
      (order.state==="ready"?order.accepted===null:count(order.accepted??undefined) && !!order.accepted));
  } else check(!v.ownerOrder && (copyPin ? v.mode==="copy" && v.snapshot===copyPin : v.mode==="mounted"));
  v.lanes.forEach(validateRow);
  if (v.sourceDigests) check(!!order && hash(v.sourceDigests.input) && hash(v.sourceDigests.output) &&
    v.lanes.every(row=>row.state==="completed" && !!row.facts));
  else check(!v.lanes.some(row=>row.facts));
  check(v.lanes.every(r=>r.state==="new") || v.lanes.every(r=>r.state!=="new"));
  if (previous) {
    check(v.snapshot===previous.snapshot && v.at===previous.at && v.expires===previous.expires &&
      v.phase===previous.phase && v.mode===previous.mode);
    v.lanes.forEach((row,i)=>{
      const old=previous.lanes[i];
      check((row.revision??0)>=(old.revision??0) && row.attempts>=old.attempts &&
        (!old.receipt || old.receipt===row.receipt));
    });
  }
  return v;
}

export function laneCounts(rows:Row[]) {
  const total=(...states:Row["state"][])=>rows.filter(r=>states.includes(r.state)).length;
  return {completed:total("completed"),queued:total("queued"),active:total("running"),
    paused:total("paused"),blocked:total("timeout","interrupted","failed"),claimed:rows.filter(r=>r.attempts).length};
}

// Only the browser's existing owner-visible text can be displayed. An offset
// from a different revision, an expired copy or a split Unicode point is invalid.
export async function boundFacts(view:Review,input:string,output:string,original?:string) {
  const refs=view.sourceDigests;
  if (!refs) {
    check(!view.lanes.every(row=>row.state==="completed"));
    return undefined;
  }
  check(view.mode==="order" && refs.output===original && await checksum(input)===refs.input &&
    await checksum(output)===refs.output && Date.now()<view.expires);
  const sources:SourceText={input:[...input],output:[...output]};
  for (const row of view.lanes) {
    const facts=row.facts;
    check(facts && line(facts.summary) && Array.isArray(facts.marks) && facts.marks.length<=12);
    for (const mark of facts.marks) {
      check(mark && (mark.source==="input" || mark.source==="output") && typeof mark.attention==="boolean" &&
        line(mark.label) && mark.label.length<=80 && count(mark.line) && count(mark.start) && count(mark.end));
      const chars=sources[mark.source];
      check(mark.start<mark.end && mark.end<=chars.length && mark.end-mark.start<=96 &&
        mark.line===1+chars.slice(0,mark.start).filter(c=>c==="\n").length);
    }
  }
  return sources;
}

export function passage(text:SourceText,mark:Coordinate) {
  const chars=text[mark.source],left=Math.max(0,mark.start-22),right=Math.min(mark.end+22,chars.length);
  return {before:(left?"…":"")+chars.slice(left,mark.start).join(""),
    match:chars.slice(mark.start,mark.end).join(""),
    after:chars.slice(mark.end,right).join("")+(right<chars.length?"…":"")};
}
