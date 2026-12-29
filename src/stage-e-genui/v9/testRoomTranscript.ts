import type {Room, Turn} from "./conversationClient";
import {formatTranscript,readTranscript} from "./roomTranscript.ts";

let checks=0;
function check(ok:unknown) {
  if (!ok) throw new Error("记录缺页、来源错误、已变更或含私有标记");
  checks++;
}
async function refuse(run:()=>Promise<unknown>) {
  try {await run();} catch {check(true);return;}
  throw new Error("不应交付这份记录");
}
const room:Pick<Room,"id"|"revision"|"latest"|"labelVersion"|"jobs">={
  id:"private-room",revision:5,latest:"private-5",labelVersion:2,jobs:[]};
const turn=(n:number):Turn=>({id:"private-"+n,turn:n,at:1000*n,mode:"note",text:"交换会 "+n,quote:null,
  record:null,replies:[],marks:{me:{version:1,saved:true,rating:"check"}},origin:{room:"private-elsewhere",turn:1,actor:"me"}});
let reads=0;
const service={
  view:async()=>{reads++;return {room:room.id,turns:[turn(4),turn(5)],rooms:[room]};},
  open:async(id:string,n:number)=>({room:id,turns:n>2?[turn(n-2),turn(n-1)]:[turn(1)]}),
};
const complete=await readTranscript(service,room,()=>true);
check(complete.map(t=>t.turn).join()==="1,2,3,4,5" && reads===2);
for(const json of [false,true]){
  const body=formatTranscript("活动组织",complete,json);
  check(!/private-|marks|saved|rating|origin/.test(body));
  check(body.includes("交换会 1") && body.indexOf("交换会 5")>body.indexOf("交换会 4"));
}
const summary:Turn={...turn(6),mode:"brief",replies:[{state:"answered",actor:"private-actor",name:"负责汇总",
  job:8,model:"本机",at:123,text:"纸张 210 元，机动金 190 元。",totals:{scope:"final",attention:true,
    note:"超出预算。",calculation:"210 + 190 = 400 元",proposal:"可把机动金改为 90 元。"}}]};
for(const json of [false,true]){
  const body=formatTranscript("原始答复与核对",[summary],json);
  check(body.includes("机动金 190 元") && body.includes("可选调整") && body.includes("改为 90 元"));
  check(!body.includes("private-actor"));
}
await refuse(()=>readTranscript({...service,open:async()=>({room:room.id,turns:[]})},room,()=>true));
await refuse(()=>readTranscript({...service,open:async()=>({room:"other",turns:[turn(1),turn(2),turn(3)]})},room,()=>true));
await refuse(()=>readTranscript({...service,open:async()=>({room:room.id,turns:[turn(1),turn(3)]})},room,()=>true));
await refuse(()=>readTranscript(service,{...room,revision:8},()=>true));
await refuse(()=>readTranscript(service,{...room,latest:"private-2"},()=>true));
await refuse(()=>readTranscript(service,{...room,jobs:[{actor:"member",state:"queued"}]},()=>true));
let allowed=true;
await refuse(()=>readTranscript({...service,open:async(id,n)=>{allowed=false;return service.open(id,n);}},room,()=>allowed));
let view=0;
await refuse(()=>readTranscript({...service,view:async()=>({...await service.view(),rooms:[
  {...room,labelVersion:view++===0 ? room.labelVersion : room.labelVersion+1}]})},room,()=>true));
console.log("通过话题导出检查",checks,"项");
