import type { Discussion, Entry, Topic } from "./discussions";
import { findLines, ideas, readLearning } from "./learningTimeline.ts";

function check(ok:unknown) {
  if (!ok) throw new Error("想法可见性、来源或提醒状态不符");
}

const idea:Topic = {id:"d-"+"a".repeat(24),text:"想好下周安排",revision:5,status:"open",
  updatedAt:5,selected:"先试用",needsReview:false};
const history:Entry[] = [
  {at:1,revision:1,kind:"create",text:idea.text},
  {at:2,revision:2,kind:"option",option:"先试用"},
  {at:3,revision:3,kind:"choose",option:"先试用",reason:"观察一周"},
  {at:4,revision:4,kind:"outcome",text:"实际比预期慢",impact:"unclear"},
  {at:5,revision:5,kind:"remember",trigger:"下次试用",outcomeRevision:4},
];
const base:Discussion = {...idea,actionAllowed:false,original:idea.text,options:["先试用"],reason:"观察一周",
  advice:null,evidence:[],history,pins:[{trigger:"下次试用",outcomeRevision:4}],
  outcomes:[{at:4,revision:4,text:"实际比预期慢",option:"先试用",impact:"unclear",verified:false}],
  reminderMatches:[{at:4,topicId:"d-"+"b".repeat(24),trigger:"其他想法",outcomeRevision:4,
    text:"不得引用的跨想法内容",option:"其他做法",impact:"unclear",verified:false}]};
let note = base;
let reads = 0;
const client = {async read(id:string) {check(id === idea.id); reads++; return note;}};
const hidden:Topic = {...idea,hidePreview:true};
const withdrawn:Topic = {...idea,status:"withdrawn"};
check(ideas([hidden,withdrawn,idea],"").length === 1);
check(!ideas([hidden,withdrawn],"试用").length && ideas([idea],"先 试 用")[0] === idea);
check(!ideas([{...idea,needsReview:true}],"试用").length);
check(!await readLearning(client,hidden) && !await readLearning(client,withdrawn) && reads === 0);
const data = await readLearning(client,idea);
check(reads === 1 && data?.observations[0].revision === 4 && data.decisions[0].detail === "观察一周");
check(findLines(data!.observations,"下次试用").length === 1);
check(!JSON.stringify(data).includes("跨想法"));
for (note of [{...base,hidePreview:true},{...base,status:"withdrawn"},{...base,id:"d-"+"b".repeat(24)},
  {...base,revision:6},{...base,history:[...history.slice(0,4),{at:5,revision:5,kind:"withdraw"}]}] as Discussion[]) {
  check(!await readLearning(client,idea));
}
async function change(event:Entry, fields:Partial<Discussion>) {
  note = {...base,...fields,revision:6,history:[...history,event]};
  return readLearning(client,note);
}
const paused = await change({at:6,revision:6,kind:"pause"},{status:"paused"});
check(paused?.observations[0].reminder?.includes("暂停"));
const forgotten = await change({at:6,revision:6,kind:"forget",outcomeRevision:4},{pins:[]});
check(forgotten?.observations[0].reminder === "提醒已停用" && !JSON.stringify(forgotten).includes("下次试用"));
const changed = await change({at:6,revision:6,kind:"revise",text:"换方向"},{pins:[],selected:null,text:"换方向"});
check(changed?.observations[0].reminder?.includes("失效") && !JSON.stringify(changed).includes("下次试用"));
const cleared = await change({at:6,revision:6,kind:"clear"},{selected:null});
check(cleared?.decisions[0].title.includes("取消选择") && cleared.observations[0].reminder?.includes("已记住"));
console.log("PASS 隐藏、撤回、跨想法、按需读取、选择取消、提醒来源、暂停、停用、换方向与过期版本");
