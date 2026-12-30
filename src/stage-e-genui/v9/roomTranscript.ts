import type {Reply, Room, Turn} from "./conversationClient";

type Page={room:string;turns:Turn[]};
type Edition=Pick<Room,"id"|"revision"|"latest"|"labelVersion"|"jobs">;
type Source={
  view(id:string):Promise<Page & {rooms:Edition[]}>;
  open(id:string,before:number):Promise<Page>;
};

export const states = {running:"正在回复", queued:"排队中", cancelled:"已取消", unknown:"结果待核", answered:"已回件"};
const modes={roundtrip:"转交并回传",ask:"提问",brief:"分工后汇总",each:"分别回答",relay:"轮流回答",named:"点名多人",
  lookup:"查本机记录",note:"本机笔记，未发送"};
const stable=(room:Edition)=>room.jobs.every(j=>j.state!=="running" && j.state!=="queued");

// A search result or a paged screen is not an archive. Ask for the live tail,
// walk backwards without holes, then confirm the same authorized version.
export async function readTranscript(source:Source,room:Edition,active:()=>boolean) {
  function check(value:unknown):asserts value {
    if (!value || !active()) throw new Error("对话有变或未能核对完整记录，请重新打开。");
  }
  const snapshot=async()=>{
    const viewed=await source.view(room.id);
    const current=viewed.rooms.find(r=>r.id===room.id);
    check(viewed.room===room.id && current && current.revision===room.revision &&
      current.latest===room.latest && current.labelVersion===room.labelVersion && stable(current));
    return viewed;
  };
  check(Number.isSafeInteger(room.revision) && room.revision>0 && stable(room));
  let page:Page=await snapshot();
  const rows:Turn[]=[];
  let cursor=room.revision;
  check(page.turns.at(-1)?.id===room.latest);
  for (;;) {
    check(page.room===room.id && page.turns.length>0);
    for (let n=page.turns.length-1;n>=0;--n) {
      const item=page.turns[n];
      check(item.turn===cursor && cursor>0 && item.replies.every(r=>r.state in states &&
        (r.state==="answered" ? !!r.text : r.state==="unknown" || r.state==="cancelled")));
      rows.push(item);
      cursor--;
    }
    if (!cursor) break;
    page=await source.open(room.id,cursor+1);
  }
  if (page.turns.length<rows.length) await snapshot();
  return rows.reverse();
}

// Only fields necessary to read this conversation. No local paths, room keys,
// related-room content, owner flags, budgets, private marks or draft fields.
function publicReply(r:Reply) {
  return {author:r.name,status:states[r.state],time:r.at ? new Date(r.at).toISOString() : undefined,
    assignment:r.assignment,model:r.model,text:r.text,inputTokens:r.prompt,outputTokens:r.completion,
    durationMs:r.elapsedMs,notes:[r.overLength,r.calculation && "提问复算　"+r.calculation,...(r.conflicts ?? []),
      ...(r.totals ? [r.totals.scope==="final" ? "仅核对最终方案" : "",r.totals.calculation,r.totals.note,
        r.totals.proposal ? "可选调整　"+r.totals.proposal : ""] : [])].filter(Boolean)};
}

export function formatTranscript(title:string,turns:Turn[],json:boolean) {
  const entries=turns.map(t=>({number:t.turn,time:new Date(t.at).toISOString(),mode:t.transfer ? "同区文件，未附原件" : modes[t.mode],
    quote:t.quote ? {author:t.quote.name,text:t.quote.text} : undefined,
    text:t.text,record:t.record || undefined,replies:t.replies.map(publicReply)}));
  if (json) return JSON.stringify({format:"zhan-dialogue-v1",title,entries},null,2);
  const lines=["绽 · "+title,"本机话题记录，共 "+entries.length+" 条。时间为 UTC。成员回复为讨论意见。"];
  for (const t of entries) {
    lines.push("","第 "+t.number+" 条　"+t.mode+"　"+t.time);
    if (t.quote) lines.push("引用 "+t.quote.author+" 的原话",t.quote.text);
    lines.push("我",t.text);
    if (t.record) lines.push("本机记录",t.record);
    for (const r of t.replies) {
      lines.push([r.author,r.status,r.time,r.model].filter(Boolean).join("　"));
      if (r.assignment) lines.push(r.assignment);
      if (r.text) lines.push(r.text);
      if (r.durationMs!==undefined)
        lines.push("输入 "+r.inputTokens+"，输出 "+r.outputTokens+" 个词元　用时 "+r.durationMs+" 毫秒");
      for (const note of r.notes) lines.push("本机提示　"+note);
    }
  }
  return lines.join("\n")+"\n";
}
