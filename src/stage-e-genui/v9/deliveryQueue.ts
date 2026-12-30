import type {Room} from "./conversationClient.ts";
import {byPosition, paused, type Ticket} from "./deliveryJournal.ts";

export const deliveries={all:"全部消息",sending:"发送中",first:"队首优先",queued:"等待投递",
  paused:"已暂停",error:"异常",delivered:"已送到"};
export const replies={all:"全部回复任务",running:"在跑",queued:"排队中",unknown:"结果待核",cancelled:"已取消",answered:"已回复"};
export type MailFilter=keyof typeof deliveries;
export type ReplyFilter=keyof typeof replies;
type State=Room["jobs"][number]["state"];
type MailState=Exclude<MailFilter,"all"|"first">;
export type DeliveryRow={ticket:Ticket;state:MailState;order?:number;room?:Room;latest?:Room};
type ReplyRow={room:Room;actor:string;state:State;confirmed:boolean};
const priority:Record<MailState,number>={sending:0,queued:1,paused:2,error:3,delivered:4};
const replyOrder:Record<State,number>={running:0,queued:1,unknown:2,cancelled:3,answered:4};

function status(t:Ticket):MailState {
  if (paused(t)) return "paused";
  if (t.phase==="failed" || t.phase==="dead") return "error";
  return t.phase;
}

// Only the current turn has reply states in the server's room list. A local
// retained ticket can belong to an older turn or a completely different room.
export function queueView(entries:Ticket[],rooms:Room[]) {
  const topics=new Map(rooms.map(room=>[room.id,room]));
  const receipts=new Map<string,string>();
  const messages:DeliveryRow[]=entries.map(ticket=>{
    const room=topics.get(ticket.post.room);
    const latest=room?.latest && room.latest===ticket.post.requestId ? room : undefined;
    if (latest && ticket.phase==="delivered") receipts.set(latest.id,latest.latest);
    return {ticket,state:status(ticket),room,latest};
  });
  messages.sort((a,b)=>priority[a.state]-priority[b.state] ||
    (a.state==="error" || a.state==="delivered" ? b.ticket.changed-a.ticket.changed : byPosition(a.ticket,b.ticket)));
  const counts:Record<MailFilter,number>={all:messages.length,sending:0,queued:0,first:0,paused:0,error:0,delivered:0};
  for (const row of messages) {
    counts[row.state]++;
    if (row.state==="queued") row.order=counts.queued;
  }
  counts.first=counts.queued ? 1 : 0;
  const jobs:ReplyRow[]=[];
  const actors=new Set<string>(), running=new Set<string>(), queued=new Set<string>();
  const work:Record<ReplyFilter,number>={all:0,running:0,queued:0,answered:0,cancelled:0,unknown:0};
  let incomplete=false;
  for (const room of rooms) {
    if (!Array.isArray(room.jobs)) {incomplete=true;continue;}
    const seen=new Set<string>();
    for (const job of room.jobs) {
      if (!room.latest || !Number.isSafeInteger(room.revision) || room.revision<1 ||
          !job || !job.actor || !room.people.includes(job.actor) || seen.has(job.actor) ||
          !Object.hasOwn(replyOrder,job.state)) {
        incomplete=true;continue;
      }
      seen.add(job.actor);
      actors.add(job.actor);
      if (job.state==="running") running.add(job.actor);
      if (job.state==="queued") queued.add(job.actor);
      work[job.state]++;work.all++;
      jobs.push({actor:job.actor,state:job.state,room,confirmed:receipts.get(room.id)===room.latest});
    }
  }
  jobs.sort((a,b)=>replyOrder[a.state]-replyOrder[b.state] || b.room.updated-a.room.updated);
  return {messages,counts,jobs,work,actors:[...actors],running:running.size,queued:queued.size,incomplete};
}

export function filterMessages(rows:DeliveryRow[],filter:MailFilter) {
  return rows.filter(row=>filter==="all" || row.state===filter || filter==="first" && row.order===1);
}

// Apply filters before pagination. A previously selected member or status that
// no longer has work must not silently show another person's jobs.
export function replyLanes(jobs:ReplyRow[],filter:ReplyFilter,actor:string,limit:number) {
  const matching=jobs.filter(job=>(!actor || actor===job.actor) && (filter==="all" || job.state===filter));
  const lanes=new Map<string,ReplyRow[]>();
  for (const job of matching.slice(0,limit)) {
    if (!lanes.has(job.actor)) lanes.set(job.actor,[]);
    lanes.get(job.actor)!.push(job);
  }
  return {lanes:[...lanes.entries()],total:matching.length};
}
