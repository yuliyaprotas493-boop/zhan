import { listFiles, previewFile, quoteLines } from "./roomFileIndex.ts";
import { materialTypes } from "./materialDiff.ts";
import type { Topic } from "./conversationClient";

export type FileInfo = { name:string; size:number; sha256:string };
export type Inbox = { actor:string; name:string; verified:number|null };
export type Source = { id:string; actor:string; name:string };
export type Receipt = FileInfo & { id:string; at:number; turn:number; recipients:Inbox[]; source:Source|null };
export type TransferPage = { revision:number; archived:boolean; session:string; rows:Receipt[]; next:number|null; focus?:Receipt };
export const accept = materialTypes+",.pdf,.png,.jpg,.jpeg";
export const typesHint = "文本、Markdown、CSV 最多 256 KB，PNG、JPEG、PDF 最多 512 KB。";
const uuid = (x:unknown): x is string => typeof x === "string" &&
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(x);
const positive = (x:unknown) => typeof x === "number" && Number.isSafeInteger(x) && x>0;
const name = (x:unknown) => typeof x === "string" && x.trim() && !/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(x);

function check(ok:unknown, error="未能核对文件回执，请刷新后重试。"): asserts ok {
  if (!ok) throw new Error(error);
}

function format(file: Pick<FileInfo,"name"|"size">) {
  const n=file.name;
  check(name(n) && n.trim()===n && !n.startsWith(".") && !/[/\\:*?"<>|]/.test(n) &&
    [...n].length<=120 && new TextEncoder().encode(n).length<=240 &&
    !/private[ _-]?key|api[ _-]?key|access[ _-]?key|password|passwd|credential|secret|token|id_rsa|id_ed25519|\.env\b|私钥|密钥|密码|口令|凭据|令牌/i.test(n),
    "请避开隐藏文件、凭据、路径和过长的文件名。");
  const ext = n.slice(n.lastIndexOf(".")).toLowerCase();
  check(accept.split(",").includes(ext),"文件格式不支持。"+typesHint);
  const text = materialTypes.split(",").includes(ext);
  check(positive(file.size) && file.size <= (text ? 256 : 512)*1024,"文件为空或太大。"+typesHint);
  return {ext,text};
}

export function validInfo(file:FileInfo) {
  format(file);
  check(typeof file.sha256==="string" && /^[a-f0-9]{64}$/.test(file.sha256));
}

function receipt(value:unknown, room:Topic, id?:string):Receipt {
  const r=value as Receipt;
  check(r && uuid(r.id) && (!id || r.id===id) && positive(r.turn) && positive(r.at));
  validInfo(r);
  check(Array.isArray(r.recipients) && r.recipients.length && r.recipients.length<=room.people.length &&
    r.recipients.every(p => p && room.people.includes(p.actor) && name(p.name) &&
      (p.verified===null || positive(p.verified))) && new Set(r.recipients.map(p=>p.actor)).size===r.recipients.length);
  check(r.source===null || (r.source && uuid(r.source.id) && room.people.includes(r.source.actor) &&
    name(r.source.name) && !r.recipients.some(p => p.actor===r.source!.actor)));
  return r;
}

export function response(value:unknown, room:Topic) {
  const data=value as TransferPage & {version:number;actionAllowed:boolean;room:string;receipt?:unknown;
    actor?:string;proof?:string;bytes?:string};
  check(data?.version===1 && data.actionAllowed===false && data.room===room.id && uuid(data.session) &&
    (data.revision===0 || positive(data.revision)) && typeof data.archived==="boolean");
  return data;
}

export function page(value:unknown, room:Topic, before?:number, focus?:string):TransferPage {
  const data=response(value,room);
  check(Array.isArray(data.rows) && data.rows.length<=16);
  let after=before ?? data.revision+1;
  for (const row of data.rows) {
    check(receipt(row,room).turn<after);
    after=row.turn;
  }
  check(data.next===null || (data.rows.length && data.next===after));
  if (focus) receipt(data.focus,room,focus);
  return data;
}

export function confirmed(value:unknown, room:Topic, id:string, expected?:{
  file: FileInfo; to:string[]; source?:Source;
}):Receipt|null {
  const data=response(value,room);
  if (!expected && data.receipt===null) return null;
  const r=receipt(data.receipt,room,id);
  check(r.turn<=data.revision);
  if (expected) {
    const {file,to,source}=expected;
    check(r.sha256===file.sha256 && r.size===file.size && r.name===file.name &&
      to.length===r.recipients.length && to.every((p,i)=>r.recipients[i].actor===p) &&
      r.source?.id===source?.id && r.source?.actor===source?.actor);
  }
  return r;
}

export async function sha(bytes:ArrayBuffer) {
  check(globalThis.crypto?.subtle, "当前浏览器不支持本机校验，请用本机安全连接。");
  const digest=await crypto.subtle.digest("SHA-256",bytes);
  return [...new Uint8Array(digest)].map(n=>n.toString(16).padStart(2,"0")).join("");
}

export async function checkedOriginal(file:File) {
  const {text,ext}=format(file);
  if (text) listFiles([file]); // validate the original relative path before reading
  const raw=await file.arrayBuffer();
  check(raw.byteLength===file.size,"文件读取不完整，请重选。");
  const bytes=new Uint8Array(raw);
  if (text) {
    // Run the same UTF-8 and private material checks on the exact bytes being sent.
    await previewFile(listFiles([new File([raw],file.name)]).items[0]);
  } else {
    const magic=ext===".png" ? [137,80,78,71,13,10,26,10] : ext===".pdf" ? [37,80,68,70,45] : [255,216,255];
    check(magic.every((n,i)=>bytes[i]===n),"文件内容与扩展名不符。");
  }
  return {info:{name:file.name,size:file.size,sha256:await sha(raw)},raw};
}

export async function prepare(file:File) {
  const {info,raw}=await checkedOriginal(file);
  const bytes=new Uint8Array(raw);
  let binary="";
  for (let i=0; i<bytes.length; i+=16384) binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
  return {...info,bytes:btoa(binary)};
}

export async function verifiedBytes(value:unknown, room:Topic, original:Receipt, actor:string) {
  const data=response(value,room);
  const r=receipt(data.receipt,room,original.id);
  check(r.name===original.name && r.sha256===original.sha256 && r.size===original.size &&
    data.actor===actor && r.recipients.some(p=>p.actor===actor) && original.recipients.some(p=>p.actor===actor)
    && uuid(data.proof) && typeof data.bytes==="string" && data.bytes.length===4*Math.ceil(r.size/3));
  const raw=Uint8Array.from(atob(data.bytes),char=>char.charCodeAt(0));
  check(raw.length===r.size && await sha(raw.buffer)===r.sha256,"文件校验失败，没有下载。");
  return {file:new Blob([raw],{type:"application/octet-stream"}),proof:data.proof};
}

export type TransferDraft = { room:string; revision:number; actor:string; id:string; sha256:string; text:string };
export const quotable = (item:Receipt) => format(item).text;

export function memberLabel(room:Topic,actor:string,original:string,current?:string) {
  const index=room.people.indexOf(actor);
  check(index>=0 && name(original));
  const position=room.people.length>1 ? "（话题第 "+(index+1)+" 位）" : "";
  return original+position+(current && current!==original ? "，现名 "+current : "");
}

export function recipientLabel(room:Topic,item:Receipt,actor:string,current?:string) {
  const box=item.recipients.find(p=>p.actor===actor);
  check(box);
  return memberLabel(room,actor,box.name,current);
}

export type TransferScope = {room:Topic;visible:boolean;archived:boolean;responding:boolean;connection:string|undefined;blocked?:boolean};
export function transferAccess(scope:TransferScope,data?:Pick<TransferPage,"revision"|"archived"|"session">) {
  const read=!!(scope.visible && data && !scope.archived && !data.archived && scope.connection &&
    scope.connection===data.session && scope.room.revision===data.revision);
  return {read,send:read && !scope.blocked && !scope.responding && (scope.room.kind!=="swarm" || !!scope.room.revision)};
}

function currentReceipt(value:unknown,room:Topic,item:Receipt,session:string) {
  const current=response(value,room);
  check(!current.archived && current.session===session && current.revision===room.revision,
    "话题或本机连接已变化，请刷新收件箱。");
  const record=confirmed(current,room,item.id,{file:item,to:item.recipients.map(p=>p.actor),source:item.source??undefined});
  check(record && record.turn===item.turn && record.at===item.at && record.source?.name===item.source?.name &&
    record.recipients.every((p,i)=>p.name===item.recipients[i].name));
  return record;
}

// A tab switch may happen while fetching, hashing or confirming. A confirmation
// already submitted can finish on the server, but can never trigger a late download.
export async function downloadOriginal(call:(fields:Record<string,unknown>)=>Promise<unknown>,current:()=>boolean,
    room:Topic,item:Receipt,actor:string,session:string) {
  const box={id:item.id,actor,sha256:item.sha256};
  if (!current()) return;
  const raw=await call({...box,op:"fetch"});
  if (!current()) return;
  currentReceipt(raw,room,item,session);
  const {proof,file}=await verifiedBytes(raw,room,item,actor);
  if (!current()) return;
  const confirmation=await call({...box,op:"confirm",proof});
  if (!current()) return;
  const entry=currentReceipt(confirmation,room,item,session);
  check(entry.recipients.find(p=>p.actor===actor)?.verified,"还不能确认取回记录，请刷新后重试。");
  return {entry,file};
}

// Read-only fetch. Deliberately discard the download proof instead of confirming receipt.
export async function transferLines(value:unknown,room:Topic,item:Receipt,actor:string,session:string) {
  check(quotable(item));
  currentReceipt(value,room,item,session);
  const {file}=await verifiedBytes(value,room,item,actor);
  return previewFile(listFiles([new File([file],item.name)]).items[0]);
}

export function transferDraft(room:Topic,item:Receipt,actor:string,lines:string[],selected:Set<number>,current?:string):TransferDraft {
  receipt(item,room);
  check(quotable(item) && item.turn<=room.revision && selected.size>0 &&
    [...selected].every(n=>Number.isSafeInteger(n) && n>=0 && n<lines.length) &&
    [...selected].some(n=>lines[n].trim()),"请至少选一行有文字的内容。");
  const label=recipientLabel(room,item,actor,current);
  const text=quoteLines(item.name,lines,selected)+"\n\n同区收件人　"+label+"\n原件 SHA-256　"+item.sha256;
  check(Array.from(text).length<=1200,"连同出处超过 1200 字，请减少所选行数。");
  return {room:room.id,revision:room.revision,id:item.id,actor,sha256:item.sha256,text};
}
