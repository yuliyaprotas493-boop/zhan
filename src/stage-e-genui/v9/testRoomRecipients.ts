import {groupAdvisers, suggested, mentionPrefix,recipients,teamOrder,replyProgress,activeReplies} from "./roomRecipients.ts";
import type {Room} from "./conversationClient";
import type {Member} from "./membersClient";

let checks=0;
function same(a:unknown,b:unknown) {
  if (JSON.stringify(a)!==JSON.stringify(b)) throw Error("点名或交接结果不符 "+JSON.stringify(a));
  checks++;
}
const participants:Member[]=["全局决策","财政与账本","文案","战略规划","独立审查"].map((purpose,i)=>({
  id:String(i),name:purpose,status:"active",purpose
}));
const ids=participants.map(p=>p.id);
same(suggested(participants,"预算和海报"),["0","1","2"]);
same(groupAdvisers(ids,"0",participants,"不超过300元的活动海报和验收"),["1","4"]);
same(groupAdvisers(ids,"1",participants,"预算和文案"),["2"]);
same(groupAdvisers(ids,"0",participants,"明天出发"),["3"]);
same(groupAdvisers(["0","2"],"0",participants,"预算"),["2"]);
same(groupAdvisers(ids,"0",participants.map(p=>p.id==="1"?{...p,status:"paused"}:p),"预算"),["3"]);
same(groupAdvisers(ids,"gone",participants,"预算"),[]);
same(groupAdvisers(["0"],"0",participants,"预算"),[]);
const room={kind:"group"} as const;
const list:Member[]=["礼部","兵部一席","兵部二席","Muse"].map((name,i)=>({id:String(i),name,purpose:"",status:"active"}));
const parse=(text:string)=>mentionPrefix(room,text)!;
const choose=(text:string)=>recipients(parse(text),list);
same(mentionPrefix({kind:"direct"},"@礼部 你好"),undefined);
same(parse("给 someone@example.org 发信"),undefined);
same(parse("@礼部 ＠兵部一席：写一句").raw,"@礼部 ＠兵部一席：");
same(parse("@礼部@兵部一席 写一句").tokens.length,2);
same(choose("@礼部@兵部一席 写一句").chosen?.map(m=>m.id),["0","1"]);
same(choose("＠兵部二席、@礼 @兵部二席：各说一句").chosen?.map(m=>m.id),["2","0"]);
same(choose("@礼部 @礼部 测试").chosen?.map(m=>m.id),["0"]);
same(choose("@muse @兵部 比较").options?.map(m=>m.id),["1","2"]);
same(choose("@muse @兵部 比较").token,{key:"兵部",start:6,end:9});
same(choose("@礼 @局外 缺少成员").options,[]);
same(choose("@礼 @").options?.length,4);
same(choose("@礼部").options?.map(m=>m.id),["0"]);
same(choose("@muse @礼部 看法").chosen?.map(m=>m.id),["3","0"]);
same(parse("@礼 ".repeat(20)).tokens.length,7);
same(parse("@礼   请回复 user@host").raw,"@礼   ");
same(parse("@礼 @兵部一席🐝").tokens[1].end,"@礼 @兵部一席🐝".length);
const group={people:["0","1","2"],lead:"1"};
same(teamOrder(group),["1","0","2"]);
same(teamOrder({...group,lead:"3"}),["0","1","2"]);
same(group.people,["0","1","2"]);
same(replyProgress([{actor:"2",state:"queued"}],list),"正在排队");
same(replyProgress([{actor:"1",state:"answered"},{actor:"2",state:"running"},
  {actor:"0",state:"queued"}],list),"兵部二席 正在回复 · 已回 1/3");
same(replyProgress([{actor:"missing",state:"running"}],list),"正在回复");
const waiting:Pick<Room,"jobs"|"id">[]=[
  {id:"A",jobs:[{actor:"2",state:"queued"},{actor:"0",state:"answered"},{actor:"3",state:"unknown"}]},
  {id:"B",jobs:[{actor:"2",state:"running"},{actor:"1",state:"queued"},{actor:"0",state:"cancelled"}]},
];
same(activeReplies(waiting).map(r=>[r.room.id,r.actor,r.state]),
  [["B","2","running"],["A","2","queued"],["B","1","queued"]]);
same(activeReplies([{jobs:[]}]),[]);
same(waiting.map(w=>w.id),["A","B"]);
console.log("点名、多成员路由与交接顺序通过 "+checks+" 项");
