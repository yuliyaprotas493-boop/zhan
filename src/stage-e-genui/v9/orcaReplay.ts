export const states={queued:"排队",running:"进行中",waiting:"等待",paused:"暂停",failed:"失败",completed:"完成",cancelled:"取消"};
const changes={goal_created:"创建目标",goal_enrolled:"登记目标",task_created:"创建任务",task_updated:"更新任务",task_state:"变更状态"};
const attention={failed:"失败提醒",question:"提问",approval:"审批",takeover:"接管请求",reply:"回复"};
const actions={open:"新增",resolved:"已处理",dismissed:"已忽略",cancelled:"已取消"};
type State=keyof typeof states;
type Item={seq:number;at:number;taskId:string} & (
  {kind:keyof typeof changes;revision:number;state:State;stateFrom?:State;stateTo?:State} |
  {kind:"attention_opened"|"attention_closed";attentionId:string;attentionType:keyof typeof attention;attentionState:keyof typeof actions}
);
type Mark="baseline"|"start"|"seen";
export type Replay={
  connected:true; source:string; snapshot:string; switched:boolean; history:boolean;
  mode?:"copy"; stamp?:string;
  at:number; expires:number; goal:string; revision:number; goalState:State; steps:string[]; open:number;
  state:"first"|"gap"|"older"|"changed"|"current"|"pending";resetRequired:boolean;
  floor:number;latest:number;position:number|null;origin:Mark|null;proof?:string;
  after:number; through:number; more:boolean; items:Item[];
};
export type Copy=Replay | {connected:false;stamp?:string};
type Request={op:"history";after:number;snapshot:string} | {op:Mark;through:number;proof:string;snapshot:string};
function check(ok:unknown):asserts ok {
  if (!ok) throw Error("事件副本或阅读位置有变化，请刷新后再核对。");
}
const hash=(s:unknown)=>typeof s==="string" && /^[0-9a-f]{64}$/.test(s);
const count=(n:unknown)=>Number.isSafeInteger(n) && (n as number)>=0;
const date=(n:number)=>count(n) && n>0 && n<=8640000000000000;
export const replayFile="orca-replay.json";
export class ReplayFileError extends Error {}
export async function prepareReplay(file:File,expected:string,signal:AbortSignal) {
  const snapshot=expected.trim().toLowerCase();
  if (file.name!==replayFile || !file.size || file.size>256*1024)
    throw new ReplayFileError("请选择导出的 orca-replay.json，文件不能超过 256 KiB。");
  if (!hash(snapshot)) throw new ReplayFileError("请输入导出时单独保存的 64 位 SHA-256。");
  const bytes=new Uint8Array(await file.arrayBuffer());
  check(!signal.aborted && bytes.length===file.size);
  const digest=await crypto.subtle.digest("SHA-256",bytes);
  if (Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,"0")).join("")!==snapshot)
    throw new ReplayFileError("文件与导出摘要不一致，请重新核对。");
  check(!signal.aborted);
  const parts=[],span=3*8192;
  for (let n=0;n<bytes.length;n+=span)
    parts.push(btoa(String.fromCharCode(...bytes.subarray(n,n+span))));
  return {name:replayFile,size:bytes.length,snapshot,data:parts.join("")};
}
export type ReplayFile=Awaited<ReturnType<typeof prepareReplay>>;

export function readReplay(raw:unknown,request?:Request,source?:string,selected?:{snapshot:string;stamp?:string}):Copy {
  const r=raw as Copy & {version:number;actionAllowed:false};
  check(r?.version===1 && r.actionAllowed===false);
  if (r.connected===false) {check(!request && !selected && (r.stamp===undefined || hash(r.stamp)));return r;}
  check(selected ? r.mode==="copy" && hash(r.stamp) && r.snapshot===selected.snapshot &&
    (!selected.stamp || r.stamp===selected.stamp) : r.mode===undefined && r.stamp===undefined);
  const now=Date.now();
  check(r.connected===true && hash(r.snapshot) && hash(r.goal) && date(r.at) && date(r.expires) && r.at<=now && now<r.expires &&
    typeof r.source==="string" && /^[0-9a-f]{12}$/.test(r.source) && typeof r.switched==="boolean" &&
    Object.hasOwn(states,r.goalState) && count(r.open) && count(r.revision) && r.revision>0 &&
    Array.isArray(r.steps) && r.steps.length<=1000 && r.steps.every(hash) &&
    new Set([r.goal,...r.steps]).size===r.steps.length+1);
  check((!request || r.snapshot===request.snapshot && r.source===source) && r.history===(request?.op==="history") &&
    ["first","gap","older","changed","current","pending"].includes(r.state) &&
    (r.position===null ? r.state==="first" && r.origin===null :
      r.state!=="first" && count(r.position) && ["seen","start","baseline"].includes(r.origin!)));
  check([r.after,r.floor,r.latest,r.through].every(count) && r.floor<=r.after && r.after<=r.through && r.through<=r.latest &&
    r.latest-r.floor<=200 && r.more===(r.through<r.latest) && r.resetRequired===["gap","older","changed"].includes(r.state));
  if (r.state==="gap") check(r.position!<r.floor);
  if (r.state==="current") check(r.position===r.latest);
  if (r.state==="pending") check(r.position!>=r.floor && r.position!<r.latest);
  if (request?.op==="history") check(r.after===request.after && !r.proof);
  else {
    check(r.after===(r.state==="pending"?r.position:r.latest));
    if (request) check(r.position===request.through && r.origin===request.op);
    if (["first","gap","pending"].includes(r.state)) check(hash(r.proof));
  }
  check(Array.isArray(r.items) && r.items.length===r.through-r.after && r.items.length<=20 && (!r.more || r.items.length>0));
  r.items.forEach((item,i)=>{
    check(item?.seq===r.after+i+1 && date(item.at) && hash(item.taskId));
    if ("attentionId" in item) check(hash(item.attentionId) && ["attention_opened","attention_closed"].includes(item.kind) &&
      Object.hasOwn(actions,item.attentionState) && Object.hasOwn(attention,item.attentionType) &&
      (item.kind==="attention_opened")===(item.attentionState==="open"));
    else check(Object.hasOwn(changes,item.kind) && Object.hasOwn(states,item.state) && count(item.revision) && item.revision>0 &&
      (item.kind!=="task_state" || item.state===item.stateTo && Object.hasOwn(states,item.stateFrom!)));
  });
  return r;
}

export function replayAction(page:Replay,op:Request["op"],through?:number):Request {
  const {snapshot,proof}=page;
  if (op==="history") {
    const after=through??page.floor;
    check(count(after) && after>=page.floor && after<=page.latest);
    return {op,snapshot,after};
  }
  check(!page.history && proof && hash(proof));
  if (op==="seen") {
    check(page.state==="pending" && through!==undefined && page.items.some(item=>item.seq===through));
    return {op,snapshot,proof,through};
  }
  check((op==="baseline" || op==="start") && (page.state==="first" || page.state==="gap"));
  return {op,snapshot,proof,through:op==="start"?page.floor:page.latest};
}
export function describe(item:Item,page:Replay) {
  const index=page.steps.indexOf(item.taskId);
  const target=item.taskId===page.goal?"目标":index<0?"原任务":"步骤 "+(index+1);
  if ("attentionId" in item) return target+"　"+attention[item.attentionType]+actions[item.attentionState];
  if (item.kind==="task_state") return target+"　"+states[item.stateFrom!]+" → "+states[item.state];
  return (item.taskId===page.goal?"":target+"　")+changes[item.kind]+"，"+states[item.state];
}
