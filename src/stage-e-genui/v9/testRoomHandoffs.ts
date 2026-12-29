import type {Quote,Topic,Turn} from "./conversationClient";
import {confirmed,destination,draftFor,handoffOrder,readHandoffs,recipients,type Respondent} from "./roomHandoffs.ts";
function check(ok:unknown,why:string) {
  if (!ok) throw Error(why);
}
function refused(work:()=>unknown) {
  try {work();} catch {return;}
  throw Error("无效证据未被拦下");
}
const room:Topic={id:"r",kind:"group",title:"讨论组",people:["a","b","c"],revision:2};
check(handoffOrder(room.people,"b","relay").join("")==="bac","当前负责人先答");
check(handoffOrder(room.people,"b","brief").join("")==="acb","汇总由负责人最后完成");
check(!handoffOrder(room.people,"gone","relay").length,"无效负责人不做安排");
const source:Quote={turn:"t",actor:"a",name:"同名",text:"保留原文"};
const bots=room.people.map(id=>({id,name:"同名",status:id==="c"?"paused":"active",purpose:"讨论"}));
const turns:Turn[]=[{id:"t",turn:1,at:10,mode:"ask",text:"请回复",quote:null,record:null,
  replies:[{job:1,actor:"a",state:"answered",name:"同名",model:"本机",at:12,text:"保留原文"}]}];
const allowed=recipients(room,source,turns,bots);
check(allowed.length===1 && allowed[0].id==="b","同名不同人，停用不收件");
check(!recipients(room,{...source,text:"换过"},turns,bots).length,"原文不符不得转交");
check(!recipients(room,source,[],bots).length,"只接受本话题实际回复");
check(!draftFor(source,"a",allowed,false),"不允许自己转给自己");
check(!draftFor(source,"c",allowed,false),"不允许跨成员");
const next=draftFor(source,"b",allowed,true);
check(next && next.to==="b" && next.mode==="ask" && next.quote===source && !("text" in next),"保留已有草稿正文");
check(!!draftFor(source,"b",allowed,false)?.text,"空白草稿可编辑，不自动发出");
const first:Respondent={actor:"a",name:"同名",state:"answered",purpose:"开题",assignment:null,at:12,received:null,links:[]};
const link={actor:"a",name:"同名",turn:2,at:12,preview:"真实意见",clipped:false};
const second:Respondent={...first,actor:"b",at:15,received:13,links:[link]};
const third:Respondent={...first,actor:"c",at:20,received:16,links:[link,{...link,actor:"b",at:15}]};
const row={turn:2,at:11,mode:"relay",question:"讨论",clipped:false,members:[first,second,third]};
const result={version:1,actionAllowed:false,room:"r",rows:[row],next:null};
check(confirmed(readHandoffs(result,room).rows[0])===3,"每份来源对每个实际接收人计一次");
const consult={...result,rows:[{...row,mode:"brief",members:[first,second]}]};
check(confirmed(readHandoffs(consult,room).rows[0])===1,"群负责人只汇总受邀成员的意见");
refused(()=>readHandoffs(consult,{...room,kind:"swarm"}));
refused(()=>readHandoffs({...consult,rows:[{...row,mode:"brief",members:[first]}]},room));
const noProof={...third,received:null};
check(confirmed(readHandoffs({...result,rows:[{...row,members:[first,second,noProof]}]},room).rows[0])===1,
  "有回答但缺少凭据不冒充送达");
check(destination(noProof).includes("缺少") && destination({...noProof,state:"unknown"}).includes("未确认"),"区分未确认结果和历史无证据");
for (const invalid of [{received:14},{state:"running"},{links:[link,link]},{actor:"b"}])
  refused(()=>readHandoffs({...result,rows:[{...row,members:[first,second,{...third,...invalid}]}]},room));
for (const invalid of [{room:"other"},{actionAllowed:true},{next:3},{rows:[row,row]}])
  refused(()=>readHandoffs({...result,...invalid},room));
console.log("成员转交、点名草稿与回执校验通过");
