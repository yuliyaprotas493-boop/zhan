import type {Quote,Room,Topic,Turn} from "./conversationClient";
import {adjusted,mayDispatch,transition,type Ticket} from "./deliveryJournal.ts";
import {queueView} from "./deliveryQueue.ts";
import {readJobs} from "./roomJobs.ts";
import {decisionRequest,readIncidents} from "./replyIncidents.ts";
import {confirmed,destination,draftFor,handoffDraft,handoffName,handoffOrder,handoffTitle,readHandoffs,readMemberHandoffs,recipients,
  returnDraft,returnRequest,type Respondent} from "./roomHandoffs.ts";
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

const swarm:Topic={...room,id:"s",kind:"swarm"};
const similar={...room,id:"other"};
const topics=[room,swarm,similar,{...room,id:"elsewhere",goal:"工单"},{...room,id:"unrelated",people:["b","c"]}];
check(handoffName(room,first)!==handoffName(room,second),"不同回执的同名成员按话题位置区分");
check(handoffTitle(room,"a",topics).endsWith("2/2）") &&
  handoffTitle(room,"a",topics)!==handoffTitle(similar,"a",topics) &&
  handoffTitle(room,"a",topics)===handoffTitle(room,"a",[...topics].reverse()) &&
  handoffTitle(swarm,"a",topics)==="蜂群 · 讨论组","同名话题按所属群区分，排除工单与无关群");
const incoming={job:12,room:"r",turn:2,started:11,actor:"b",name:"同名",state:"answered",at:15,received:13,
  links:[{turn:1,actor:"a",name:"同名",at:10}]};
const outgoing={...incoming,room:"s",actor:"c",job:10,links:[{turn:2,actor:"b",name:"同名",at:12}]};
const personal={version:1,actionAllowed:false,actor:"b",rows:[incoming,outgoing],next:9};
const page=readMemberHandoffs(personal,"b",[room,swarm]);
check(page.rows.length===2 && destination(page.rows[0]).includes("已核对"),"跨群核对转入和转出");
check(readMemberHandoffs({...personal,rows:[]},"b",[room],10).next===9,"空页仍能继续向前查");
for (const bad of [{actor:"c"},{actionAllowed:true},{rows:[outgoing,incoming]},{rows:[incoming,incoming]},{next:11}])
  refused(()=>readMemberHandoffs({...personal,...bad},"b",[room,swarm]));
for (const bad of [{room:"missing"},{turn:3},{actor:"c"},{received:8},{received:16},{state:"unknown"},
  {links:[link,link]},{links:[{...link,turn:3}]},{links:[{...link,at:null}]},{links:[{...link,actor:"outside"}]}])
  refused(()=>readMemberHandoffs({...personal,rows:[{...incoming,...bad}]},"b",[room]));
refused(()=>readMemberHandoffs(personal,"b",[{...room,kind:"direct"},swarm]));
refused(()=>readMemberHandoffs(personal,"b",[room,{...swarm,goal:"工单"}]));
refused(()=>readMemberHandoffs(personal,"b",[room,swarm],12));
refused(()=>readMemberHandoffs({...personal,rows:[]},"b",[room],9));
const transfer=readHandoffs({...consult,rows:[{...row,id:"second",mode:"brief",members:[first,second]}]},room).rows[0];
const request=returnRequest(room,transfer,second,link,bots);
check(request?.draft.author==="a" && request.draft.actor==="b" && request.draft.source===2,"只向原作者返回接手人的意见");
const data={...request,version:1,actionAllowed:false,received:13,at:15,
  quote:{turn:"second",actor:"b",name:"同名",text:"接手人的完整答复"}};
const reply:Turn={...turns[0],id:"second",turn:2,replies:[{...turns[0].replies[0],actor:"b",at:15,text:data.quote.text}]};
const prepared=returnDraft(data,room,transfer,second,link,[reply],bots,false);
check(prepared.mode==="ask" && prepared.to==="a" && prepared.quote===data.quote && !!prepared.text,"带回原文，准备点名草稿");
check(!("text" in returnDraft(data,room,transfer,second,link,[],bots,true)),"旧页单条复核，已有正文原样保留");
for (const bad of [{actionAllowed:true},{room:"s"},{revision:3},{draft:{...request?.draft,author:"b"}},
  {quote:{...data.quote,actor:"c"}},{quote:{...data.quote,turn:"other"}},{quote:{...data.quote,text:"换过"}},
  {received:14},{at:16}])
  refused(()=>returnDraft({...data,...bad},room,transfer,second,link,[reply],bots,false));
for (const bad of [{archived:true},{kind:"direct" as const},{goal:"工单"},{people:["b","c"]},{revision:1}])
  check(!returnRequest({...room,...bad},transfer,second,link,bots),"已归档、非本群或过期不返还");
for (const who of ["a","b"])
  check(!returnRequest(room,transfer,second,link,bots.map(b=>b.id===who?{...b,status:"paused"}:b)),"任一方停用不能点名");
const returned={turn:3,actor:"a",received:17,at:18,quote:{turn:"second",actor:"b"}};
const proof={...result,rows:[{...transfer,members:[first,{...second,links:[{...link,returned}]}]}]};
const later={...room,revision:3};
const verified=readHandoffs(proof,later).rows[0];
check(confirmed(verified)===1 && !returnRequest(later,verified,verified.members[1],verified.members[1].links[0],bots),
  "已核对回传不重复计入正向回执或再填草稿");
for (const bad of [{turn:2},{turn:4},{actor:"b"},{at:16},{received:14},{quote:{turn:"original",actor:"b"}},
  {quote:{turn:"second",actor:"a"}}])
  refused(()=>readHandoffs({...result,rows:[{...transfer,members:[first,
    {...second,links:[{...link,returned:{...returned,...bad}}]}]}]},later));
const auto=handoffDraft(source,"roundtrip:b",allowed,true,bots);
check(auto?.mode==="roundtrip" && auto.to==="b" && auto.quote===source && !("text" in auto),
  "自动回传需显式选择，已有正文不动");
check(handoffDraft(source,"b",allowed,false,bots)?.mode==="ask","普通点名仍只回答一次");
for (const id of ["a","c","other",""])
  check(!handoffDraft(source,"roundtrip:"+id,allowed,false,bots),"不接受本人、停用或群外对象");
check(!handoffDraft(source,"roundtrip:b",allowed,false,bots.map(b=>({...b,status:"paused"}))),"原作者停用不再接回");
const reverse={...returned,turn:2};
const autoSource={...link,turn:1,returned:reverse};
const outbound={...second,links:[autoSource]};
const incomingLink={...link,actor:"b",at:15};
const closing={...first,received:17,at:18,links:[incomingLink]};
const autoRow={...row,id:"second",mode:"roundtrip",members:[outbound,closing]};
const autoPage={...result,rows:[autoRow]};
const pair=readHandoffs(autoPage,room).rows[0];
check(confirmed(pair)===2 && pair.members[0].links[0].returned?.turn===pair.turn,
  "同轮核对两次输入，收尾按同轮定位");
check(!returnRequest(room,pair,closing,incomingLink,bots),"收尾后不再提供自动回传链");
const waiting={...closing,received:null,state:"queued",at:null};
const initial={...outbound,links:[{...link,turn:1}]};
const partial=readHandoffs({...result,rows:[{...autoRow,members:[initial,waiting]}]},room).rows[0];
check(confirmed(partial)===1 && !returnRequest(room,partial,initial,initial.links[0],bots),
  "原作者仍排队，只算已核对的前半程");
for (const invalid of [
  {id:undefined}, {members:[outbound]}, {members:[outbound,closing,third]},
  {members:[closing,outbound]}, {members:[initial,closing]}, {members:[outbound,waiting]},
  {members:[{...outbound,received:null},closing]},
  {members:[outbound,{...closing,links:[{...incomingLink,turn:1}]}]},
  {members:[outbound,{...closing,links:[{...incomingLink,actor:"c"}]}]},
  {members:[{...outbound,links:[{...autoSource,actor:"c"}]},closing]},
  {members:[{...outbound,links:[{...autoSource,turn:2}]},closing]},
  {members:[outbound,{...closing,links:[incomingLink,autoSource]}]},
  {members:[outbound,{...closing,received:16}]},
  {members:[outbound,{...closing,at:19}]},
  {members:[outbound,{...closing,links:[{...incomingLink,returned:reverse}]}]},
])
  refused(()=>readHandoffs({...result,rows:[{...autoRow,...invalid}]},room));
for (const invalid of [{turn:3},{actor:"b"},{received:16},{at:19},{quote:{turn:"original",actor:"b"}}])
  refused(()=>readHandoffs({...result,rows:[{...autoRow,
    members:[{...outbound,links:[{...autoSource,returned:{...reverse,...invalid}}]},closing]}]},later));
const ticket:Ticket={stamp:"original",position:1,phase:"queued",created:10,changed:10,attempt:0,due:10,
  post:{requestId:"second",room:room.id,title:room.title,kind:"group",people:room.people,revision:1,mode:"roundtrip",
    text:"请核对",quote:{turn:"t",actor:"a"},to:"b",connection:"first-grant"}};
const paused={...adjusted([ticket],ticket,"pause",12),stamp:"held"};
check(!mayDispatch([paused],paused) && queueView([paused],[]).counts.paused===1,"暂停的是整轮请求");
refused(()=>transition(paused,"sending",13));
const resumed={...adjusted([paused],paused,"resume",14),stamp:"resumed"};
check(mayDispatch([resumed],resumed) && resumed.post===ticket.post,"恢复不改动原收件人、引用、请求或授权");
const leased=transition(resumed,"sending",15);
refused(()=>transition(transition(leased,"failed",16),"queued",17));
const settled={...transition(leased,"delivered",17),stamp:"receipt"};
const active:Room={...room,latest:"second",mode:"roundtrip",lead:"a",updated:17,topic:"讨论",preview:"",
  boardVersion:0,todoCount:0,unread:0,firstUnread:null,alias:"",pinned:false,archived:false,labelVersion:0,by:null,
  jobs:[{actor:"b",state:"running"},{actor:"a",state:"queued"}]};
const live=queueView([settled],[active]);
check(live.running===1 && live.queued===1 && live.work.all===2 && live.jobs.every(job=>job.confirmed),
  "一份登记回执对应两项单独核对的任务");
const tasks=active.jobs.map((j,i)=>({...j,job:i+2,name:j.actor,finished:null,after:i?[2]:[]}));
const lane={room:room.id,turn:2,mode:"roundtrip",at:12,quoted:1,members:tasks};
const jobs={version:1,actionAllowed:false,room:null,state:null,rows:[lane],next:null,
  counts:{running:1,answered:0,queued:1,unknown:0,cancelled:0}};
check(readJobs(jobs,{},[active]).rows[0].members[1].after[0]===2,"收尾任务只依赖接手人");
refused(()=>readJobs({...jobs,rows:[{...lane,members:[tasks[0],{...tasks[1],after:[]}]}]}, {},[active]));
const interruptions=tasks.map((j,i)=>({job:j.job,actor:j.actor,name:j.name,state:i?"cancelled":"unknown",
  room:room.id,turn:2,lead:false,mode:"roundtrip",registered:12,finished:21,proof:(i?"a":"b").repeat(64),
  n:null,at:null,decision:null})).reverse();
const interrupted=readIncidents({version:1,actionAllowed:false,session:"latest",pending:2,settled:0,
  scope:null,rows:interruptions,history:false,next:null},{history:false});
check(decisionRequest(interrupted,interrupted.rows[0],"stopped").job===3 &&
  decisionRequest(interrupted,interrupted.rows[1],"checked").job===2,"分别核对取消和结果未知");
refused(()=>decisionRequest(interrupted,interrupted.rows[1],"stopped"));
console.log("转交、点名草稿、自动回传、队列暂停、中断与回执校验通过");
