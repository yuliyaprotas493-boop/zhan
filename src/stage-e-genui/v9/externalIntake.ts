// Only local, user-selected projections. Never interpret a row as an instruction,
// credentials, a permission or proof that an external service accepted anything.
type IssueEvent={kind:string;at?:number;closed?:boolean};
type Confirmation={deliveries:number;confirmed:number;lastConfirmedAt:number|null};
export type IntakeRow={confirmation?:Confirmation;key:string;from:string;text:string;at?:number;closed?:boolean;ambiguous?:boolean;
  received?:boolean;localQueue?:boolean;issueId?:string;message?:boolean;receivedAt?:number;events?:IssueEvent[];unchecked?:boolean};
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
    valid(row.msg_type==="text" && (row.sender_type===undefined || row.sender_type==="" || row.sender_type==="user"));
  }
  const id=bot ? row.messageId : row.message_id;
  valid(typeof id==="string" && /^[a-zA-Z0-9_-]{1,200}$/.test(id));
  const text=clean(row.text,4000).replace(/@_user_\d+\s*/g,"").trim();
  valid(text);
  const key=await hash("feishu:"+id);
  return {key,from:"飞书消息 "+key.slice(0,8),text,message:true};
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

function confirmation(value:unknown):Confirmation|undefined {
  if(value===null)return undefined;
  const r=object(value);
  fields(r,"deliveries confirmed lastConfirmedAt");
  const {deliveries,confirmed,lastConfirmedAt}=r;
  valid(typeof deliveries==="number"&&Number.isSafeInteger(deliveries)&&deliveries>0&&
    typeof confirmed==="number"&&Number.isSafeInteger(confirmed)&&confirmed>=0&&confirmed<=deliveries&&
    (confirmed===0?lastConfirmedAt===null:typeof lastConfirmedAt==="number"&&Number.isSafeInteger(lastConfirmedAt)&&lastConfirmedAt>0&&lastConfirmedAt<=253402300799));
  return {deliveries,confirmed,lastConfirmedAt:lastConfirmedAt as number|null};
}

async function issues(docs:Fields[]) {
  const events=new Map<string,Issue>(), receipts=new Map<string,IntakeRow>();
  const byId=new Map<string,string>();
  const unchecked=new Set<string>();
  let skipped=0,total=0;
  for (const doc of docs) {
    const localQueue=doc.schema==="zhan.github-local-received/v1";
    const counted=localQueue || doc.schema==="zhan.github-received/v2";
    const fresh=counted||doc.schema==="zhan.github-received/v1";
    fields(doc,fresh ? "schema items" : "enabled limit items");
    if (!fresh && doc.enabled===false) throw new IntakeError("这份旧版收件箱未启用，无法读取工单。");
    valid(fresh || doc.enabled===true && doc.limit===100);
    valid(Array.isArray(doc.items) && doc.items.length>0 && doc.items.length<=100);
    total+=doc.items.length;
    let tag="";
    for (const item of doc.items) {
      const row=object(item);
      if (fresh) {
        fields(row,"id repositoryTag reference receivedAt title status"+(counted?" queue":""));
        valid(row.status==="received" && typeof row.repositoryTag==="string" &&
          (!tag || row.repositoryTag===tag) && Number.isSafeInteger(row.receivedAt));
        tag=row.repositoryTag;
        const {id,key,from,at}=await issue({...row,kind:"issue",title:""});
        const text=clean(row.title,512);
        valid([...text].length<=256);
        const next={key,from,text,at,received:true,issueId:id,localQueue,confirmation:counted?confirmation(row.queue):undefined};
        if (localQueue) valid(next.confirmation);
        const prior=receipts.get(key);
        if ((prior && JSON.stringify(prior)!==JSON.stringify(next)) || (byId.has(id) && byId.get(id)!==key))
          throw new IntakeError("收件摘要存在编号或内容冲突，请重新导出。");
        byId.set(id,key);receipts.set(key,next);
        continue;
      }
      if (row.source!=="github" || row.queue!=="github_issues" || row.status!=="processed") {
        // A queued or failed status update is not proof of closure or reopening,
        // but it does make the status of this ticket uncertain.
        if (row.source==="github" && row.queue==="github_issues" && row.kind==="issue_status")
          unchecked.add((await issue(row)).key);
        skipped++;continue;
      }
      const entry=await issue(row), old=events.get(entry.id);
      if (old && JSON.stringify(entry)!==JSON.stringify(old))
        throw new IntakeError("同一工单事件出现不同摘要，请核对旧版副本。");
      events.set(entry.id,entry);
    }
  }
  const groups=new Map<string,IntakeRow>();
  for (const e of [...events.values()].sort((a,b)=>(b.at ?? 0)-(a.at ?? 0) || b.id.localeCompare(a.id))) {
    if (byId.has(e.id) && (byId.get(e.id)!==e.key || e.kind!=="issue"))
      throw new IntakeError("收件编号与旧版处理记录不一致，请核对原件。");
    if (!groups.has(e.key)) groups.set(e.key,{key:e.key,from:e.from,text:e.text,at:e.at,events:[]});
    const group=groups.get(e.key)!;
    group.events!.push({kind:e.kind,at:e.at,closed:e.closed});
    if (group.closed===undefined) group.closed=e.closed;
    if (e.kind==="issue") {
      if (group.issueId && group.issueId!==e.id)
        throw new IntakeError("同一仓库编号对应不同工单，请核对来源。");
      group.issueId=e.id;
    }
  }
  // The initial receipt only covers issues.opened. Never let a later pull
  // timestamp overrule a closure in the processed event history.
  for (const [key,row] of receipts) {
    const group=groups.get(key);
    if (!group) groups.set(key,row);
    else {
      if (group.issueId && group.issueId!==row.issueId)
        throw new IntakeError("同一仓库编号的收件与旧版工单身份不同，请核对原件。");
      group.received=true;
      group.receivedAt=row.at;
      group.confirmation=row.confirmation;
      group.localQueue=row.localQueue;
    }
  }
  // Event identity is not a clock. Contrary states without a clear order
  // remain read-only, even when a receipt exists in another file.
  for (const group of groups.values()) {
    if (unchecked.has(group.key)) group.unchecked=true;
    const changes=group.events?.filter(e=>e.closed!==undefined)??[];
    if (changes.some(c=>c.closed!==changes[0].closed && (c.at===undefined || c.at===changes[0].at)))
      group.ambiguous=true;
  }
  if (!groups.size) throw new IntakeError("没有已处理的 GitHub 工单摘要。待处理、失败和其它来源未导入。");
  const rows=[...groups.values()].sort((a,b)=>Number(!!draftBlock(a))-Number(!!draftBlock(b)));
  return {rows,skipped,merged:total-skipped-groups.size};
}

export function draftBlock(row:IntakeRow) {
  if (row.ambiguous) return "工单开关记录的时间缺失或冲突，无法判定先后。请在仓库核实当前状态。";
  if (row.closed) return "这份副本显示工单已关闭，仅供回看。";
  if (row.unchecked) return "还有未处理或失败的工单状态变动，请在仓库核实后重新导出。";
  if (!row.message && !row.issueId) return "缺少最初的工单记录，无法核对身份。请同时选入包含初次处理记录的旧版摘要。";
  return "";
}

async function parseBatch(values:unknown[]) {
  const docs=values.filter(v=>!Array.isArray(v) && "items" in object(v));
  if (docs.length) {
    if (docs.length!==values.length) throw new IntakeError("请分开选择飞书消息和 GitHub 工单。");
    return issues(docs.map(object));
  }
  const messages=new Map<string,IntakeRow>();
  let total=0;
  for (const value of values) {
    const list=Array.isArray(value) ? value : [value];
    valid(list.length>0 && list.length<=100);
    total+=list.length;
    for (const item of list) {
      const row=await message(object(item)),prior=messages.get(row.key);
      if (prior && prior.text!==row.text) throw new IntakeError("同一飞书消息出现不同正文，请核对副本。");
      messages.set(row.key,row);
    }
  }
  return {rows:[...messages.values()],skipped:0,merged:total-messages.size};
}

export function parseIntake(value:unknown) {
  return parseBatch([value]);
}

// JSON.parse silently overwrites duplicate fields. Count the property separators
// outside quoted strings against the keys that survived parsing.
export function decode(text:string) {
  let keys=0,quoted=false;
  const value=JSON.parse(text,(_,v)=>{
    if (v && typeof v==="object" && !Array.isArray(v)) keys+=Object.keys(v).length;
    return v;
  });
  for (let i=0;i<text.length;i++) {
    if (quoted && text[i]==="\\") i++;
    else if (text[i]==='"') quoted=!quoted;
    else if (!quoted && text[i]===":") keys--;
  }
  if (keys!==0) throw new IntakeError("副本有重复字段，请核对后重新导出。");
  return value;
}

export const feishuStates={present:"已注入",missing:"未注入",invalid:"格式待核对"};
type ConfigurationState=keyof typeof feishuStates;
export type FeishuCheck={
  checkedAt:number;appState:ConfigurationState;secretState:"present"|"missing";
  chatState:ConfigurationState;chatTag:string|null;
};

async function readProjection(file:File) {
  valid(/\.json$/i.test(file.name) && file.size>0 && file.size<=1024);
  const data=await file.arrayBuffer();
  valid(data.byteLength===file.size);
  return object(decode(new TextDecoder("utf-8",{fatal:true}).decode(data)));
}

export async function readFeishuCheck(file:File):Promise<FeishuCheck> {
  const row=await readProjection(file);
  fields(row,"schema checkedAt connected sent appState secretState chatState chatTag");
  const {schema,checkedAt,connected,sent,appState,secretState,chatState,chatTag}=row;
  const isState=(v:unknown):v is ConfigurationState=>typeof v==="string" && Object.hasOwn(feishuStates,v);
  valid(schema==="zhan.feishu-config-check/v1" && connected===false && sent===false &&
    typeof checkedAt==="number" && Number.isSafeInteger(checkedAt) && checkedAt>0 && checkedAt<=253402300799 &&
    isState(appState) && isState(chatState) && (secretState==="present" || secretState==="missing"));
  valid(chatTag===null || typeof chatTag==="string" && /^[a-f0-9]{12}$/.test(chatTag));
  valid((chatState==="present")===(chatTag!==null));
  return {checkedAt,appState,secretState,chatState,chatTag:typeof chatTag==="string"?chatTag:null};
}

export function feishuCheckHint(check:FeishuCheck,now:number) {
  if (check.checkedAt*1000>now) return "自查时间在未来，请先核对本机时钟。";
  if (now-check.checkedAt*1000>300000) return "这份自查已超过 5 分钟，配置可能已变，请重新核对。";
  return check.appState==="present" && check.secretState==="present" && check.chatState==="present" ?
    "自查时三项已注入。尚未联网核验凭据或群权限。" : "配置未齐或编号格式待核对。";
}

const bindingLabels={
  unbound:"导出时没有本机登记。",
  pending:"导出时只在本机登记，尚未核验机器人是否在群，不能发送提醒。",
  verified:"记录显示核验时机器人在目标群。发送权限仍需另行确认。",
  revoked:"本机已撤销绑定，企业权限请向管理员核对。",
  expired:"登记已过期，不能用于发送提醒。"
};
export type FeishuBinding={
  checkedAt:number;status:keyof typeof bindingLabels;chatTag:string|null;
  preparedAt:number|null;expiresAt:number|null;verifiedAt:number|null;revokedAt:number|null;
};
const timeField=(v:unknown):v is number=>typeof v==="number" && Number.isSafeInteger(v) && v>0 && v<=253402300799;
const tagField=(v:unknown):v is string=>typeof v==="string" && /^[a-f0-9]{12}$/.test(v);

export async function readFeishuBinding(file:File):Promise<FeishuBinding> {
  return bindingRecord(await readProjection(file));
}
function bindingRecord(row:Fields):FeishuBinding {
  fields(row,"schema checkedAt status appTag chatTag preparedAt expiresAt verifiedAt revokedAt");
  const {schema,checkedAt,status,appTag,chatTag,preparedAt,expiresAt,verifiedAt,revokedAt}=row;
  valid(schema==="zhan.feishu-binding/v1" && timeField(checkedAt) &&
    typeof status==="string" && Object.hasOwn(bindingLabels,status));
  if (status==="unbound") {
    valid([appTag,chatTag,preparedAt,expiresAt,verifiedAt,revokedAt].every(v=>v===null));
    return {status,checkedAt,chatTag:null,preparedAt:null,expiresAt:null,verifiedAt:null,revokedAt:null};
  }
  valid(tagField(chatTag) && tagField(appTag) && timeField(preparedAt) && timeField(expiresAt) &&
    preparedAt<=checkedAt && preparedAt<expiresAt && expiresAt-preparedAt<=86400);
  valid(verifiedAt===null || timeField(verifiedAt) && verifiedAt>=preparedAt && verifiedAt<expiresAt && verifiedAt<=checkedAt);
  if (status==="revoked") {
    valid(timeField(revokedAt) && revokedAt>=(typeof verifiedAt==="number"?verifiedAt:preparedAt) && revokedAt<=checkedAt);
  } else {
    valid(revokedAt===null && (status==="expired" ? expiresAt<=checkedAt :
      expiresAt>checkedAt && (status==="verified")===(verifiedAt!==null)));
  }
  return {status:status as keyof typeof bindingLabels,checkedAt,chatTag,preparedAt,expiresAt,
    verifiedAt:verifiedAt as number|null,revokedAt:revokedAt as number|null};
}

function localEnvelope(raw:unknown,keys:string) {
  const row=object(raw);
  fields(row,"version liveDispatch actionAllowed connected revision "+keys);
  valid(row.version===1&&row.liveDispatch===false&&row.actionAllowed===false&&typeof row.connected==="boolean");
  return row;
}

export type BindingDesk={revision:string;record:FeishuBinding|null;target:{appTag:string;chatTag:string}|null};
export function currentBinding(raw:unknown):BindingDesk {
  const row=localEnvelope(raw,"record target");
  const {revision,record,target}=row;
  valid(typeof revision==="string"&&hex.test(revision));
  if (!row.connected) {
    valid(record===null&&target===null);
    return {revision,record:null,target:null};
  }
  const active=bindingRecord(object(record));
  if (target===null)return {revision,record:active,target:null};
  const ids=object(target);
  fields(ids,"appTag chatTag");
  const {appTag,chatTag}=ids;
  valid(tagField(appTag)&&tagField(chatTag));
  return {revision,record:active,target:{appTag,chatTag}};
}

export type InboxPage={revision:string|null;validUntil:number|null;page:number;more:boolean;rows:IntakeRow[]};
export async function currentIssues(raw:unknown,page:number,expected?:string):Promise<InboxPage> {
  const row=localEnvelope(raw,"document validUntil page more");
  const {revision,validUntil,more,document}=row;
  valid(row.page===page&&Number.isSafeInteger(page)&&page>0&&page<=1_000_000&&typeof more==="boolean");
  if (!row.connected) {
    valid(!expected&&page===1&&revision===null&&document===null&&validUntil===null&&!more);
    return {revision:null,validUntil:null,page,more,rows:[]};
  }
  valid(typeof revision==="string"&&hex.test(revision)&&(expected===undefined||revision===expected)&&
        (page===1||!!expected)&&typeof validUntil==="number"&&Number.isSafeInteger(validUntil));
  if(document!==null) {
    const doc=object(document);
    valid((doc.schema==="zhan.github-local-received/v1"||doc.schema==="zhan.github-received/v2")&&
          Array.isArray(doc.items)&&doc.items.length>0&&doc.items.length<=100&&(!more||doc.items.length===100));
  }else valid(!more&&page===1);
  const rows=document===null?[]:(await parseIntake(document)).rows;
  valid(validUntil>Date.now()&&validUntil<=Date.now()+901000);
  return {revision,validUntil,page,more,rows};
}

export function feishuBindingHint(record:FeishuBinding,now:number) {
  if (record.checkedAt*1000>now) return "导出时间在未来，请先核对本机时钟。";
  if (record.status!=="revoked" && record.expiresAt && record.expiresAt*1000<=now) return bindingLabels.expired;
  if (now-record.checkedAt*1000>300000) return "这份记录已超过 5 分钟，请重新导出核对。";
  return bindingLabels[record.status];
}

export function reminderId(local:string) {
  return hash(local);
}

const reminderLabels={
  unknown:"本机记录中没有可核对的发送结果，请人工确认，勿补发。",
  reserved:"此提醒已占位，尚未取得接口确认，请人工核对，勿重发。",
  confirmed:"本机记录显示飞书接口曾接收此提醒，不代表已读、审批或处理。"
};

export async function readFeishuStatus(file:File,id:string) {
  const row=await readProjection(file);
  fields(row,"schema checkedAt eventTag status");
  const {schema,checkedAt,eventTag,status}=row;
  valid(schema==="zhan.feishu-status/v1" && timeField(checkedAt) && checkedAt*1000<=Date.now() &&
    typeof status==="string" && Object.hasOwn(reminderLabels,status) && eventTag===await hash(schema+"/"+id));
  return {checkedAt,message:reminderLabels[status as keyof typeof reminderLabels]};
}

export async function readIntake(selection:File|readonly File[]) {
  const files=Array.isArray(selection) ? selection : [selection];
  if (!files.length || files.length>5 || files.some(file=>!file.size || !/\.(json|jsonl)$/i.test(file.name)) ||
      files.reduce((n,file)=>n+file.size,0)>512*1024)
    throw new IntakeError("请选择 1 至 5 份 JSON 或飞书 JSONL 副本，合计不超过 512 KB。");
  const values=[];
  for (const file of files) {
    const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    if (/\.jsonl$/i.test(file.name)) {
      const lines=text.split(/\r?\n/).filter(line=>line.trim());
      if (!lines.length || lines.length>100) throw new IntakeError("每份飞书副本应有 1 至 100 行文字消息。");
      values.push(lines.map(line=>object(decode(line))));
    } else values.push(decode(text));
  }
  return {...await parseBatch(values),files:files.length};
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
  const full=(row.localQueue?"本机队列 · ":"")+row.from+(row.text ? "\n"+row.text : "");
  if (full.length<=1200) return full;
  return full.slice(0,1194).replace(/[\uD800-\uDBFF]$/,"")+"…（节选）";
}
