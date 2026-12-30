import {currentBinding,currentIssues,feishuBindingHint,readFeishuBinding,readFeishuStatus,reminderId,checkBoard,draftBlock,feishuCheckHint,intakeToken,parseIntake,readFeishuCheck,readIntake,todoText} from "./externalIntake.ts";

function check(ok:unknown,reason:string) {
  if (!ok) throw Error(reason);
}
async function refuse(run:()=>unknown) {
  try {await run();} catch {return;}
  throw Error("应拒绝不安全或过期的副本");
}
const tag="8d9fe78e0bb10d31e27c35b840305be444fec1da49263f518967633cfd40a565";
const config={schema:"zhan.feishu-config-check/v1",checkedAt:1800000000,connected:false,sent:false,
  appState:"present",secretState:"present",chatState:"present",chatTag:tag.slice(0,12)};
const localCheck=(changes:object)=>readFeishuCheck(new File([JSON.stringify({...config,...changes})],"check.json"));
const ok=await localCheck({});
check(feishuCheckHint(ok,config.checkedAt*1000).includes("尚未联网"),"自查仅核对注入");
check(feishuCheckHint(ok,config.checkedAt*1000-1).includes("未来"),"拒绝未来报告");
check(feishuCheckHint(ok,config.checkedAt*1000+300001).includes("已超过"),"过往自查提醒");
const missing=await localCheck({chatTag:null,chatState:"invalid",secretState:"missing"});
check(feishuCheckHint(missing,config.checkedAt*1000).includes("未齐"),"缺少配置或格式异常");
for (const changes of [{appId:"private"},{appState:"constructor"},{secretState:"invalid"},{checkedAt:0},
                       {checkedAt:1.5},{connected:true},{sent:true},{chatTag:"oc_private"},{chatTag:null},
                       {chatState:"missing"},{chatState:"other"},{schema:"untrusted"}]) {
  await refuse(()=>localCheck(changes));
}
await refuse(()=>readFeishuCheck(new File([JSON.stringify(config)+" ".repeat(1024)],"check.json")));
await refuse(()=>readFeishuCheck(new File([JSON.stringify(config)],"check.log")));
await refuse(()=>readFeishuCheck(new File([JSON.stringify(config).replace("{",'{\"sent\":true,')],"check.json")));
await refuse(()=>readIntake(new File([JSON.stringify(config)],"check.json")));
const now=1_800_000_000;
const binding={schema:"zhan.feishu-binding/v1",status:"pending",checkedAt:now,appTag:tag.slice(0,12),
  chatTag:tag.slice(12,24),preparedAt:now-1,verifiedAt:null,revokedAt:null,expiresAt:now+300};
const profile=(changes:object)=>readFeishuBinding(new File([JSON.stringify({...binding,...changes})],"binding.json"));
check(feishuBindingHint(await profile({}),now*1000).includes("只在本机登记"),"登记不等于核验");
const verified={status:"verified",verifiedAt:now};
check(feishuBindingHint(await profile(verified),now*1000).includes("发送权限仍需"),"在群不证明发送权限");
check(feishuBindingHint(await profile(verified),(now+300)*1000).includes("过期"),"界面到期");
check(feishuBindingHint(await profile(verified),now*1000-1).includes("未来"),"未来记录需核对");
check(feishuBindingHint(await profile({...verified,status:"revoked",revokedAt:now}),now*1000).includes("已撤销"),"撤销");
check(feishuBindingHint(await profile({expiresAt:now,status:"expired"}),now*1000).includes("过期"),"已过期");
for(const change of [{status:"verified"},{verifiedAt:now},{status:"unbound"},{status:"expired"},{status:"revoked"},
  {status:"constructor"},{...verified,verifiedAt:now-3},{...verified,verifiedAt:now+1},{revokedAt:now},
  {appTag:null},{chatTag:"oc_private"},{token:"never-store"},{status:"verified",verifiedAt:now,expiresAt:now},
  {expiresAt:now+86400},{...verified,status:"revoked",revokedAt:now-1},{schema:"other"}]) {
  await refuse(()=>profile(change));
}
const id=await reminderId("test");
const statusDoc={schema:"zhan.feishu-status/v1",status:"unknown",checkedAt:Math.floor(Date.now()/1000),
  eventTag:await reminderId("zhan.feishu-status/v1/"+id)};
const receiptFor=(changes:object)=>readFeishuStatus(new File([JSON.stringify({...statusDoc,...changes})],"status.json"),id);
check((await receiptFor({})).message.includes("人工确认"),"未核");
check((await receiptFor({status:"confirmed"})).message.includes("不代表已读"),"只认接口确认");
check((await receiptFor({status:"reserved"})).message.includes("勿重发"),"占位不重发");
for (const change of [{eventTag:tag},{status:"constructor"},{status:"delivered"},{chatId:"oc_private"},
                       {checkedAt:statusDoc.checkedAt+100},{checkedAt:null},{schema:"other"}]) {
  await refuse(()=>receiptFor(change));
}
const bot={kind:"question",text:"退货记录在哪里？",messageId:"om_qa",chatId:"oc_qa",chatType:"group",senderOpenId:"ou_qa"};
const sdk={msg_type:"text",message_id:bot.messageId,chat_id:bot.chatId,text:"@_user_1 "+bot.text,sender_type:"user"};
const feishu=await parseIntake([bot,sdk]);
check(feishu.rows.length===1 && feishu.merged===1 && feishu.rows[0].text===bot.text,"飞书两个旧版解析器按消息合并");
check(!JSON.stringify(feishu).includes("_qa"),"飞书身份未保留");
await refuse(()=>parseIntake([bot,{...sdk,text:"其它正文"}]));
await refuse(()=>parseIntake({...bot,token:"不得导入"}));
await refuse(()=>parseIntake({...sdk,msg_type:"image"}));
await refuse(()=>parseIntake({...sdk,sender_type:"app"}));
await refuse(()=>parseIntake({header:{},event:{}}));
await refuse(()=>parseIntake(Array(101).fill(bot)));
const issue={source:"github",queue:"github_issues",status:"processed",kind:"issue",id:"a".repeat(64),reference:"#17",
  title:"任务一",receivedAt:20,url:"https://github.com/Only-Example/isolated-qa/issues/17"};
const updated={...issue,id:"b".repeat(64),kind:"issue_update",title:"任务二",receivedAt:30};
const closed={...issue,id:"c".repeat(64),kind:"issue_status",ticketStatus:"closed",receivedAt:50};
const reopened={...closed,id:"d".repeat(64),ticketStatus:"open",receivedAt:60};
const doc=(...items:unknown[])=>({enabled:true,items,limit:100});
const result=await parseIntake(doc(updated,issue,issue,{...issue,status:"pending"}));
check(result.rows.length===1 && result.merged===2 && result.rows[0].text==="任务二" && result.skipped===1,"合并重复事件与更新");
check((await parseIntake(doc(closed,updated))).rows[0].closed,"已关闭仅供查看");
check(!(await parseIntake(doc(closed,reopened))).rows[0].closed,"原记录重新打开");
check((await parseIntake(doc(closed,{...reopened,receivedAt:50}))).rows[0].ambiguous,"同秒状态冲突停止导入");
check((await parseIntake(doc({...closed,receivedAt:null},reopened))).rows[0].ambiguous,"时间未知不能推断");
const received={id:issue.id,status:"received",reference:"#17",repositoryTag:tag,title:"",receivedAt:25};
const inbox=(...items:unknown[])=>({schema:"zhan.github-received/v1",items});
const counted=(queue:unknown)=>({schema:"zhan.github-received/v2",items:[{...received,queue}]});
const confirmed={deliveries:3,confirmed:2,lastConfirmedAt:51};
const measured=(await parseIntake(counted(confirmed))).rows[0];
const spool={...counted(confirmed),schema:"zhan.github-local-received/v1"};
const localRow=(await parseIntake(spool)).rows[0];
const connected={version:1,liveDispatch:false,actionAllowed:false,connected:true,revision:tag};
const desk={...connected,record:binding,target:{chatTag:binding.chatTag,appTag:binding.appTag}};
check(currentBinding(desk).record?.chatTag===binding.chatTag,"只显示本机标签");
for(const patch of [{actionAllowed:true},{record:null},{connected:false},{revision:"other"},{appId:"ignored"},
                     {target:{...desk.target,secret:"ignored"}},{record:{...binding,status:"verified"}}])
  await refuse(()=>currentBinding({...desk,...patch}));
const live={...connected,document:spool,validUntil:Date.now()+300_000,page:1,more:false};
const direct=await currentIssues(live,1);
check(direct.rows[0].key===localRow.key&&direct.rows[0].confirmation?.confirmed===2,"直读和导出的收件身份一致");
for(const patch of [{actionAllowed:true},{connected:false},{page:2},{document:inbox(received)},{validUntil:Date.now()-1},
                     {more:true},{revision:"a".repeat(64)},{repository:"ignored"}])
  await refuse(()=>currentIssues({...live,...patch},1,tag));
check(localRow.localQueue && todoText(localRow).startsWith("本机队列") && !measured.localQueue,"保留本机队列来源");
check(await intakeToken("one",localRow)===await intakeToken("one",measured),"同一工单跨来源不重复建待办");
await refuse(()=>parseIntake({...spool,items:[{...received,queue:null}]}));
await refuse(()=>readIntake([spool,counted(confirmed)].map(d=>new File([JSON.stringify(d)],"重复.json"))));
check(measured.confirmation?.confirmed===2&&measured.confirmation.deliveries===3,"区分投递和确认次数");
check(!(await parseIntake(counted(null))).rows[0].confirmation,"旧记录不猜测确认状态");
for (const invalid of [{...confirmed,confirmed:4},{...confirmed,confirmed:true},{...confirmed,confirmed:0},
                       {...confirmed,lastConfirmedAt:null},{...confirmed,lease:"private"},undefined])
  await refuse(()=>parseIntake(counted(invalid)));
await refuse(()=>parseIntake(inbox({...received,queue:confirmed})));
const pending=await parseIntake(inbox(received,received));
check(pending.rows[0].received && pending.rows.length===1 && pending.merged===1,"收件副本去重");
check(await intakeToken("one",pending.rows[0])===await intakeToken("one",result.rows[0]),"新收件和原处理记录同工单");
await refuse(()=>parseIntake(inbox({...received,signature:"private"})));
await refuse(()=>parseIntake(inbox({...received,status:"processed"})));
await refuse(()=>parseIntake(inbox(received,{...received,id:"d".repeat(64)})));
await refuse(()=>parseIntake(inbox(received,{...received,reference:"#18"})));
await refuse(()=>parseIntake(inbox(received,{...received,title:"不同"})));
await refuse(()=>parseIntake(inbox(received,{...received,receivedAt:null})));
const second={...issue,url:"https://github.com/second/example/issues/17",id:"e".repeat(64)};
check((await parseIntake(doc(issue,second))).rows.length===2,"不同仓库的同号工单不可合并");
await refuse(()=>parseIntake(doc(issue,{...issue,title:"冲突"})));
await refuse(()=>parseIntake(doc({...issue,url:issue.url+"?secret"})));
await refuse(()=>parseIntake(doc({...issue,reference:"#19"})));
await refuse(()=>parseIntake(doc({...issue,body:"不收原文"})));
await refuse(()=>parseIntake(doc({...issue,status:"failed"})));
await refuse(()=>readIntake(new File([new Uint8Array([255])],"a.json")));
await refuse(()=>readIntake(new File(["x".repeat(524289)],"a.json")));
const local=await readIntake(new File([JSON.stringify(doc({...issue,url:undefined,repositoryTag:tag,title:""}))],"a.json"));
const token=await intakeToken("one",result.rows[0]);
check(token===await intakeToken("one",local.rows[0]),"原摘要与隐去仓库名的副本同源");
check(token!==await intakeToken("two",local.rows[0]),"不同话题的请求隔离");
check(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(token),"待办令牌格式");
const row={...feishu.rows[0],text:"😀".repeat(900)};
check(todoText(row).length<=1200 && todoText(row).endsWith("（节选）") && !/\p{Cs}/u.test(todoText(row)),"长消息安全节选");
const room={id:"one",boardVersion:1,revision:1},board={...room,room:room.id,tasks:[],archived:false};
check(checkBoard(room,token,board,false)==="new","未导入");
const receipt={key:token,done:false};
await refuse(()=>checkBoard(room,token,{...board,receipt},false,pending.rows[0].issueId));
await refuse(()=>checkBoard(room,token,{...board,receipt:{...receipt,issueId:"e".repeat(64)}},false,pending.rows[0].issueId));
check(checkBoard(room,token,{...board,receipt:{...receipt,issueId:issue.id}},false,
  pending.rows[0].issueId)==="done","能够核对最初工单身份");
await refuse(()=>parseIntake(doc(issue,{...issue,id:"b".repeat(64)})));
check(checkBoard(room,token,{...board,tasks:[receipt],receipt},false)==="open","已记入待办");
check(checkBoard(room,token,{...board,receipt},false)==="done","初始回执仍在、已完成");
await refuse(()=>checkBoard(room,token,board,true));
await refuse(()=>checkBoard(room,token,{...board,archived:true},false));
await refuse(()=>checkBoard(room,token,{...board,boardVersion:2},false));
const json=(value:unknown)=>new File([JSON.stringify(value)],"摘要.json");
const lines=(...rows:unknown[])=>new File([rows.map(row=>JSON.stringify(row)).join("\r\n")+"\n"],"飞书.jsonl");
const combined=await readIntake([json(bot),lines(sdk,{...sdk,message_id:"om_2",text:'引号 " 和冒号 : 保留'})]);
check(combined.files===2 && combined.merged===1 && combined.rows.length===2 &&
  !draftBlock(combined.rows[0]) && !JSON.stringify(combined).includes("om_2"),"飞书逐行消息与提问同编号合并，隐藏身份");
await refuse(()=>readIntake([lines(sdk),json(inbox(received))]));
await refuse(()=>readIntake([lines(sdk),json({...bot,text:"消息已修改"})]));
await refuse(()=>readIntake(lines(sdk,{event:{},header:{}})));
await refuse(()=>readIntake(lines(doc(issue))));
await refuse(()=>readIntake(lines(...Array(101).fill(sdk))));
await refuse(()=>readIntake(Array(6).fill(json(bot))));
await refuse(()=>readIntake(new File(['{"kind":"question","messageId":"om_2","text":"一","te\\u0078t":"二"}'],"a.json")));
const incoming=json(inbox({...received,receivedAt:90}));
for (const selection of [[incoming,json(doc(issue)),json(doc(closed))],[json(doc(closed,issue)),incoming]]) {
  const merged=await readIntake(selection);
  const single=merged.rows[0];
  check(single?.events?.length===2 && single.received && single.issueId===issue.id && single.closed &&
    draftBlock(single) && merged.rows.length===1,"新拉取时间与选入顺序不会覆盖已关闭的旧工单");
}
const reopenedBatch=await readIntake([json(doc(closed,issue)),incoming,json(doc(reopened))]);
check(!draftBlock(reopenedBatch.rows[0]) && reopenedBatch.rows[0].closed===false,"按有序状态记录核对重开");
check(draftBlock((await readIntake([incoming,json(doc(reopened))])).rows[0]),"缺少对照用的原工单身份只可查看");
check(draftBlock((await readIntake(json(doc(updated)))).rows[0]),"孤立工单更新不能生成待办");
check(draftBlock((await readIntake([incoming,json(doc({...closed,status:"pending"}))])).rows[0]),
  "另一份摘要含未处理的关闭事件时不能把收件视为可用");
await refuse(()=>readIntake(lines({...sdk,sender_type:false})));
check(draftBlock((await readIntake([json(doc(issue,closed)),json(doc({...reopened,receivedAt:50}))])).rows[0]),
  "跨文件同一时间状态冲突保持只读");
await refuse(()=>readIntake([incoming,json(doc({...issue,id:"f".repeat(64)}))]));
await refuse(()=>readIntake([incoming,json(doc({...issue,url:second.url}))]));
await refuse(()=>readIntake([incoming,json(doc({...closed,id:received.id}))]));
await refuse(()=>readIntake([incoming,json(inbox({...received,receivedAt:90,title:"同一摘要冲突"}))]));
await refuse(()=>readIntake([json(doc(issue)),json(doc({...issue,title:"重复工单事件内容冲突"}))]));
check((await readIntake([json(doc(issue)),json(doc(second))])).rows.length===2,"跨文件同号不同仓库不能合并");
console.log("飞书与工单副本、去重、回执、已完成待办及已有草稿保护通过");
