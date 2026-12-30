import {boundFacts,laneCounts,lanes,passage,readLanes,type Coordinate,type Lane,type Review} from "./orca_lanes.ts";

import {checksum} from "./localGoals.ts";

function check(ok:unknown,why:string):asserts ok {if (!ok) throw Error(why);}
function rejected(read:()=>unknown) {
  let failed=false;
  try {read();} catch {failed=true;}
  check(failed,"无效回执未被拒绝");
}
const now=Date.now();
const snapshot="a".repeat(64);
const view:Review={
  version:1,connected:true,actionAllowed:false,liveDispatch:false,at:now-1,expires:now+30000,
  snapshot,seal:"b".repeat(64),mode:"mounted",phase:"ready",
  lanes:(Object.keys(lanes) as Lane[]).map(key=>({key,state:"new",attempts:0})),
};
check(readLanes(view).connected,"查看原件不会启动任务");
for (const extra of [{liveDispatch:true},{actionAllowed:true},{phase:"signed"},{expires:now-1},
                     {lanes:[...view.lanes,view.lanes[0]]},{lanes:[...view.lanes].reverse()}]) {
  rejected(()=>readLanes({...view,...extra}));
}
const copy:Review={...view,mode:"copy"};
check(readLanes(copy,snapshot).connected,"手选摘要匹配");
rejected(()=>readLanes(copy));
rejected(()=>readLanes(copy,"0".repeat(64)));
rejected(()=>readLanes(view,snapshot));
const queued:Review={...view,lanes:view.lanes.map((r,i)=>({...r,state:"queued",task:"t-000"+(i+1),revision:1}))};
check(laneCounts(queued.lanes).queued===6,"六条独立排队记录");
check(readLanes(queued,undefined,view).connected,"委托后查看原任务");
const timed=structuredClone(queued);
Object.assign(timed.lanes[1],{state:"timeout",revision:2,attempts:1,receivedAt:now});
const counts=laneCounts(timed.lanes);
check(counts.blocked===1 && counts.claimed===1 && !counts.completed && counts.queued===5,"超时不算交回");
check(readLanes(timed,undefined,queued).connected,"超时待恢复");
rejected(()=>readLanes(queued,undefined,timed));
rejected(()=>readLanes({...timed,snapshot:"1".repeat(64)},undefined,timed));
rejected(()=>readLanes({...timed,connected:false},undefined,timed));
const broken=structuredClone(timed);
broken.lanes[1].state="completed";
rejected(()=>readLanes(broken));
broken.lanes[1].state="queued";
broken.lanes[1].receipt=snapshot;
rejected(()=>readLanes(broken));
const order={id:crypto.randomUUID(),snapshot,state:"ready" as const,accepted:null};
const fromOrder={...queued,mode:"order",phase:"waiting_user_acceptance",ownerOrder:order};
check(readLanes(fromOrder,undefined,undefined,order).connected,"本单与原件明确绑定");
rejected(()=>readLanes(fromOrder));
rejected(()=>readLanes(fromOrder,snapshot,undefined,order));
rejected(()=>readLanes(fromOrder,undefined,undefined,{...order,id:crypto.randomUUID()}));
rejected(()=>readLanes(fromOrder,undefined,undefined,{...order,state:"accepted",accepted:now}));
rejected(()=>readLanes({...fromOrder,phase:"user_accepted"},undefined,undefined,order));
console.log("六线本人副本、当前签收与导出状态分离、超时回执核对通过。");

const original="🙂 原话",output="文字📝\r\n周六下午三点";
const inputPin=await checksum(original),outputPin=await checksum(output);
const mark:Coordinate={source:"output",start:5,end:7,line:2,attention:false,label:"日期"};
const located:Review={...queued,mode:"order",ownerOrder:order,phase:"waiting_user_acceptance",
  sourceDigests:{input:inputPin,output:outputPin},lanes:queued.lanes.map(row=>({
    ...row,facts:{summary:"坐标测试",marks:[mark]}}))};
const source=await boundFacts(located,original,output,outputPin);
check(source && passage(source,mark).match==="周六","按 Unicode 码点标出跨行的实际文字");
async function mismatched(test:Promise<unknown>){
  let refused=false;
  try {await test;} catch {refused=true;}
  check(refused,"不同原件或越界坐标不得显示");
}
await mismatched(boundFacts(located,original+" ",output,outputPin));
await mismatched(boundFacts(located,original,output+" ",outputPin));
await mismatched(boundFacts(located,original,output,"0".repeat(64)));
mark.line=1;
await mismatched(boundFacts(located,original,output,outputPin));
mark.line=2;mark.end=200;
await mismatched(boundFacts(located,original,output,outputPin));
console.log("原话原稿摘要、Unicode 码点、行号与越界检查通过。");
