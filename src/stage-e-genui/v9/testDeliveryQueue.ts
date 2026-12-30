import {filterMessages,queueView,replyLanes} from "./deliveryQueue.ts";
import type {Room} from "./conversationClient.ts";
import type {Ticket} from "./deliveryJournal.ts";

function check(value:unknown,note:string) {
  if (!value) throw new Error("发件箱队列检查失败 · "+note);
}
function ticket(room:string,phase:Ticket["phase"],position:number):Ticket {
  return {phase,created:40,changed:50,stamp:room,attempt:0,position,due:40,
    post:{room,requestId:room+"-1",revision:0,kind:"group",people:["甲","乙"],title:"同名话题",
      mode:"each",to:null,quote:null,text:""}};
}
function topic(id:string,jobs:Room["jobs"],latest=id+"-1"):Room {
  return {id,kind:"group",title:"同名话题",people:["甲","乙"],revision:1,latest,updated:90,topic:"公开讨论",preview:"",
    lead:"甲",boardVersion:0,todoCount:0,unread:0,firstUnread:null,alias:"",pinned:false,archived:false,
    labelVersion:0,by:null,mode:"each",jobs};
}
const waiting=ticket("后投","queued",2),first=ticket("优先","queued",0);
const entries=[waiting,ticket("查回执","failed",5),ticket("重试","dead",4),
  {...ticket("暂停","queued",-1),resumeAt:45},first,ticket("发送","sending",7),ticket("已收","delivered",8)];
const rooms=[topic("已收",[{actor:"甲",state:"running"},{actor:"乙",state:"queued"}]),
  topic("旧记录",[{actor:"乙",state:"queued"},{actor:"甲",state:"cancelled"}]),
  topic("查回执",[{actor:"乙",state:"unknown"}])];
const q=queueView(entries,rooms);
check(q.counts.all===7 && q.counts.queued===2 && q.counts.first===1 && q.counts.paused===1 &&
  q.counts.sending===1 && q.counts.delivered===1 && q.counts.error===2,"暂停、投递和异常分别计数");
check(filterMessages(q.messages,"first")[0].ticket===first && filterMessages(q.messages,"queued")[1].order===2 &&
  entries[0]===waiting,"按实际位置排序，队首不重复累计，不改变原顺序");
check(q.running===1 && q.queued===1 && q.work.queued===2 && q.work.cancelled===1 && q.work.unknown===1 &&
  q.work.answered===0,"多人分工按成员计数，取消及结果待核不算成功");
check(q.jobs.filter(job=>job.confirmed).length===2 && !q.jobs.find(job=>job.state==="unknown")?.confirmed,
  "只认同一话题同一轮的确认回执");
const lanes=replyLanes(q.jobs,"queued","乙",1);
check(lanes.total===2 && lanes.lanes.length===1 && lanes.lanes[0][1].length===1,"先筛选再限量");
check(!replyLanes(q.jobs,"running","乙",20).total && !replyLanes(q.jobs,"all","陌生",20).total,
  "成员及状态筛选为空时不混入其他成员");
const mismatch=queueView([ticket("已收","delivered",1)],[topic("已收",rooms[0].jobs,"已收-2"),
  topic("另一个",rooms[0].jobs,"已收-1")]);
check(!mismatch.messages[0].latest && mismatch.jobs.every(job=>!job.confirmed),"同名话题、同号异房及旧回执不串轮次");
const restored=queueView([],rooms);
check(!restored.messages.length && restored.jobs.length===5 && restored.jobs.every(job=>!job.confirmed),
  "重启后仅凭本机真实回复重建分工");
const incomplete=queueView([],[topic("空",rooms[0].jobs,""),topic("缺人",[{actor:"丙",state:"running"}])]);
check(incomplete.incomplete && !incomplete.jobs.length,"无轮次或无有效成员的工作不得推算");
console.log("发件箱顺序、异常和成员回复分组、跨轮次隔离与重启核对通过。");
