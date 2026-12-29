// Only local, user-selected projections. Never interpret a row as an instruction,
// credentials, a permission or proof that an external service accepted anything.
export type IntakeRow={key:string;from:string;text:string;at?:number;closed?:boolean;ambiguous?:boolean;received?:boolean;issueId?:string};
type Fields=Record<string,unknown>;
type Issue=IntakeRow & {id:string;kind:string};
export class IntakeError extends Error {}
const hex=/^[0-9a-f]{64}$/;
function valid(ok:unknown):asserts ok {
  if (!ok) throw new IntakeError("请选导出的消息或工单摘要。不要选择原始回调、配置或密钥。");
}
function object(value:unknown):Fields {
  valid(value && typeof value==="object" && !Array.isArray(value));
  return value as Fields;
}
function fields(row:Fields,keys:string) {
  const allowed=new Set(keys.split(" "));
  valid(Object.keys(row).every(k=>allowed.has(k)));
}
function clean(text:unknown,limit:number) {
  valid(typeof text==="string" && text.length<=limit &&
    !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069\p{Cs}]/u.test(text));
  return text.trim();
}
async function hash(value:string) {
  if (!globalThis.crypto?.subtle) throw new IntakeError("当前连接无法安全核对重复记录，请用本机安全连接。");
  const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value));
  return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");
}

async function message(row:Fields):Promise<IntakeRow> {
  const bot=row.kind==="question";
  if (bot) fields(row,"kind text chatId messageId chatType senderOpenId");
  else {
    fields(row,"message_id chat_id chat_type msg_type text sender_open_id sender_type");
    valid(row.msg_type==="text" && (!row.sender_type || row.sender_type==="user"));
  }
  const id=bot ? row.messageId : row.message_id;
  valid(typeof id==="string" && /^[a-zA-Z0-9_-]{1,200}$/.test(id));
  const text=clean(row.text,4000).replace(/@_user_\d+\s*/g,"").trim();
  valid(text);
  const key=await hash("feishu:"+id);
  return {key,from:"飞书消息 "+key.slice(0,8),text};
}

async function issue(row:Fields):Promise<Issue> {
  fields(row,"queue id source kind title reference receivedAt url ticketStatus status proposalRequest relatedProposalRequest activeGoal repositoryTag");
  const {id,kind,title,reference,receivedAt,url,repositoryTag,ticketStatus}=row;
  valid(typeof id==="string" && hex.test(id) && typeof kind==="string" &&
    ["issue","issue_update","issue_status","issue_comment"].includes(kind));
  valid(typeof reference==="string" && /^#[1-9][0-9]{0,19}$/.test(reference));
  valid(receivedAt===null || (typeof receivedAt==="number" && receivedAt>=0 && receivedAt<=253402300799));
  valid(kind==="issue_status" ? ticketStatus==="open" || ticketStatus==="closed" : ticketStatus===undefined);
  let tag:string;
  if (repositoryTag!==undefined) {
    valid(typeof repositoryTag==="string" && hex.test(repositoryTag) && url===undefined);
    tag=repositoryTag;
  } else {
    const match=typeof url==="string" && /^https:\/\/github\.com\/([A-Za-z0-9_.-]{1,100}\/[A-Za-z0-9_.-]{1,100})\/issues\/([1-9][0-9]{0,19})$/.exec(url);
    valid(match && "#"+match[2]===reference && !match[1].split("/").some(p=>p==="." || p===".."));
    tag=await hash(match[1].toLowerCase());
  }
  return {id,kind,key:tag+reference,from:"GitHub "+tag.slice(0,8)+" "+reference,
    text:clean(title,320),at:typeof receivedAt==="number" ? receivedAt*1000 : undefined,
    closed:kind==="issue_status" ? ticketStatus==="closed" : undefined};
}

async function issues(doc:Fields) {
  fields(doc,"enabled limit items");
  if (doc.enabled===false) throw new IntakeError("这份旧版收件箱未启用，无法读取工单。");
  valid(doc.enabled===true && doc.limit===100 && Array.isArray(doc.items) && doc.items.length<=100);
  const events=new Map<string,Issue>();
  let skipped=0;
  for (const item of doc.items) {
    const row=object(item);
    if (row.source!=="github" || row.queue!=="github_issues" || row.status!=="processed") {
      skipped++;continue;
    }
    const entry=await issue(row), old=events.get(entry.id);
    if (old && JSON.stringify(entry)!==JSON.stringify(old))
      throw new IntakeError("同一工单事件出现不同摘要，请核对旧版副本。");
    events.set(entry.id,entry);
  }
  const groups=new Map<string,IntakeRow>();
  const states=new Map<string,Issue[]>();
  for (const e of [...events.values()].sort((a,b)=>(b.at ?? 0)-(a.at ?? 0) || b.id.localeCompare(a.id))) {
    if (e.closed!==undefined) states.set(e.key,[...(states.get(e.key)??[]),e]);
    const group=groups.get(e.key);
    if (!group) groups.set(e.key,{key:e.key,from:e.from,text:e.text,at:e.at,closed:e.closed});
    else if (group.closed===undefined) group.closed=e.closed;
    if (e.kind==="issue") {
      const current=groups.get(e.key)!;
      if (current.issueId && current.issueId!==e.id)
        throw new IntakeError("同一仓库编号对应不同工单，请核对来源。");
      current.issueId=e.id;
    }
  }
  // Event identity is not a clock. Never infer a reopening from hash order
  // when opposite states share a timestamp or one of them is undated.
  for (const [key,changes] of states) {
    const newest=changes[0];
    if (changes.some(c=>c.closed!==newest.closed && (c.at===undefined || c.at===newest.at)))
      groups.get(key)!.ambiguous=true;
  }
  if (!groups.size) throw new IntakeError("没有已处理的 GitHub 工单摘要。待处理、失败和其它来源未导入。");
  const rows=[...groups.values()].sort((a,b)=>Number(!!a.closed)-Number(!!b.closed));
  return {rows,skipped,merged:doc.items.length-skipped-groups.size};
}

async function received(doc:Fields) {
  fields(doc,"schema items");
  valid(Array.isArray(doc.items) && doc.items.length>0 && doc.items.length<=100);
  const groups=new Map<string,IntakeRow>(),ids=new Map<string,string>();
  let tag="";
  for (const item of doc.items) {
    const row=object(item);
    fields(row,"id repositoryTag reference receivedAt title status");
    valid(row.status==="received" && typeof row.repositoryTag==="string" &&
      (!tag || row.repositoryTag===tag) && Number.isSafeInteger(row.receivedAt));
    tag=row.repositoryTag;
    const {id,key,from,at}=await issue({...row,kind:"issue",title:""});
    const text=clean(row.title,512);
    valid([...text].length<=256);
    const next={key,from,text,at,received:true,issueId:id};
    const prior=groups.get(key);
    if ((prior && JSON.stringify(prior)!==JSON.stringify(next)) ||
        (ids.has(id) && ids.get(id)!==key) || (prior && !ids.has(id)))
      throw new IntakeError("收件摘要存在编号或内容冲突，请重新导出。");
    ids.set(id,key);
    groups.set(key,next);
  }
  return {rows:[...groups.values()] as IntakeRow[],skipped:0,merged:doc.items.length-groups.size};
}

export async function parseIntake(value:unknown) {
  if (!Array.isArray(value) && "items" in object(value)) {
    const doc=object(value);
    return doc.schema==="zhan.github-received/v1" ? received(doc) : issues(doc);
  }
  const list=Array.isArray(value) ? value : [value];
  valid(list.length>0 && list.length<=100);
  const messages=new Map<string,IntakeRow>();
  for (const item of list) {
    const row=await message(object(item)),prior=messages.get(row.key);
    if (prior && prior.text!==row.text) throw new IntakeError("同一飞书消息出现不同正文，请核对副本。");
    messages.set(row.key,row);
  }
  return {rows:[...messages.values()],skipped:0,merged:list.length-messages.size};
}

export async function readIntake(file:File) {
  if (!/\.json$/i.test(file.name) || !file.size || file.size>512*1024)
    throw new IntakeError("请选择不超过 512 KB 的非空 JSON 副本。");
  const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
  return parseIntake(JSON.parse(text));
}

// The board checks a UUID-shaped request id and retains its original receipt
// through edits and completion. Use the same slot for every version of a ticket.
export async function intakeToken(room:string,row:IntakeRow) {
  const h=await hash(JSON.stringify(["v9.external.todo",room,row.key]));
  return h.slice(0,8)+"-"+h.slice(8,12)+"-4"+h.slice(13,16)+"-"+
    (8+(parseInt(h[16],16)&3)).toString(16)+h.slice(17,20)+"-"+h.slice(20,32);
}

export function checkBoard(room:{id:string;boardVersion:number;revision:number},token:string,board:Fields,writing:boolean,issueId?:string) {
  if (writing) throw new IntakeError("此话题已有待办草稿，请先处理原草稿。");
  if (board.room!==room.id || board.archived!==false || board.boardVersion!==room.boardVersion ||
      board.revision!==room.revision || !Array.isArray(board.tasks))
    throw new IntakeError("话题有变化，请重新选择并核对。");
  const open=board.tasks.some(t=>t?.key===token);
  if (board.receipt || open) {
    if ((board.receipt as Fields)?.key!==token) throw new IntakeError("暂时无法核对原待办。");
    if (issueId && (board.receipt as Fields).issueId!==issueId)
      throw new IntakeError("同一仓库编号已有记录，但原始工单标识缺失或不同。请核对原待办和仓库。");
    return open ? "open" : "done";
  }
  if (board.tasks.length>=64) throw new IntakeError("这个话题的待办已满，先完成几项再试。");
  return "new";
}

export function todoText(row:IntakeRow) {
  const full=row.from+(row.text ? "\n"+row.text : "");
  if (full.length<=1200) return full;
  return full.slice(0,1194).replace(/[\uD800-\uDBFF]$/,"")+"…（节选）";
}
