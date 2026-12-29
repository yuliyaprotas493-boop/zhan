import {routines} from "./memberRoutines.ts";
import type {MembersClient} from "./membersClient";

const actor="a", stamp="a".repeat(64), room=crypto.randomUUID();
const item={schedule:null,stamp,next:null,history:[]};
const old={at:100,due:null,skipped:0,total:1,lines:["旧版记录"]};
const link={room,marked:1,interrupted:null,meter:2};
const row={line:"汇总",link};
const lead={...item,current:[row],history:[{...old,links:[link]},old]};
let request="";
function read(data:unknown,preview=true) {
  const client={rooms:{readTool:async (path:string,body:unknown)=>{
    if (path!=="routines") throw Error("不是例程请求");
    request=JSON.stringify(body);
    return {version:1,actor,actionAllowed:false,active:true,unavailable:false,items:{todos:item,review:item,lead:data}};
  }}} as unknown as MembersClient;
  return routines(client,actor,undefined,preview);
}
const report=await read(lead);
if (request!==JSON.stringify({actor,preview:"lead"}) || report.items.lead.current?.[0].link.room!==room ||
    report.items.lead.history[1].lines[0]!=="旧版记录") throw Error("未保留只读查询、原话题或旧记录");
await read(item,false);
for (const data of [item,{...lead,current:[row,row]}, {...lead,history:[{...old,links:[]}]},
    ...[{room:"未知"},{meter:0},{marked:1.2},{interrupted:-1},{meter:undefined}].map(change=>
      ({...lead,current:[{...row,link:{...link,...change}}]}))]) {
  if (await read(data).then(()=>true,()=>false)) throw Error("未拒绝无效定位");
}
console.log("负责人例程只读预览、历史兼容与回溯定位校验通过");
