import {checkBoard,intakeToken,parseIntake,readIntake,todoText} from "./externalIntake.ts";

function check(ok:unknown,reason:string) {
  if (!ok) throw Error(reason);
}
async function refuse(run:()=>unknown) {
  try {await run();} catch {return;}
  throw Error("应拒绝不安全或过期的副本");
}
const tag="8d9fe78e0bb10d31e27c35b840305be444fec1da49263f518967633cfd40a565";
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
console.log("飞书与工单副本、去重、回执、已完成待办及已有草稿保护通过");
