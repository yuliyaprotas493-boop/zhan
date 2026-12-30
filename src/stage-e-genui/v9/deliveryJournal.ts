import type {Post} from "./conversationClient";

// The server's session key never enters IndexedDB. The database contains only
// authenticated ciphertext, opaque request slots, and a short-lived version.
export type DeliveryScope = {key:CryptoKey; box:string};
export type Phase = "queued" | "sending" | "delivered" | "failed" | "dead";
export type Outgoing = {
  post:Post; phase:Phase; created:number; changed:number; attempt:number; due:number;
  // A paused item is still unsent. Keep its original preflight backoff.
  resumeAt?:number;
  position?:number; // encrypted logical order, including same-millisecond appends across tabs
};
export type Ticket = Outgoing & {stamp:string};
// A return is a local receipt for a cancelled request, never a sendable ticket.
export type Returned = {requestId:string;room:string;at:number;kept?:Post;stamp:string};
const returnId=(scope:DeliveryScope,id:string)=>scope.box+".return."+id;
type Sealed = {id:string; stamp:string; touched:number; iv:Uint8Array<ArrayBuffer>; encrypted:ArrayBuffer};
const name = "zhan.v9.delivery.v1";
const table = "messages";
const encoder = new TextEncoder();
const aliveFor = 12*3600*1000;
const slot = (box:string,room:string) => box+"."+room;
const range = (box:string) => IDBKeyRange.bound(box+".", box+".\uffff");
const stamp = () => crypto.randomUUID();

export const phaseText:Record<Phase,string> = {
  queued:"等待投递", sending:"正在投递", delivered:"已送达本机", failed:"送达待核", dead:"已停止尝试"
};
export const phaseNote:Record<Phase,string> = {
  queued:"已加密保存在此浏览器，恢复连接后按顺序投递。",
  sending:"正在等待本机服务确认，请勿重复发送。",
  delivered:"本机话题已登记。模型回复和成员已读需另行核对。",
  failed:"还没拿到送达回执，只查原请求，不会自动重发。",
  dead:"连接检查已达上限，消息尚未发出。可重新排队或取回草稿。"
};

export class Changed extends Error {}
export class Waiting extends Error {}

const rank=(t:Outgoing)=>t.position ?? t.created;
export const byPosition=(a:Outgoing,b:Outgoing)=>rank(a)-rank(b) || a.post.requestId.localeCompare(b.post.requestId);
export const paused=(t:Outgoing)=>t.phase==="queued" && t.resumeAt!==undefined;
export const waiting=(t:Outgoing)=>t.phase==="queued" && !paused(t);
export const deliveryLabel=(t:Outgoing)=>paused(t)?"已暂停":phaseText[t.phase];
export const deliveryNote=(t:Outgoing)=>paused(t)?"已暂停这条消息，其他消息可照常投递。":phaseNote[t.phase];
// A resumed or promoted slot may precede an older sender. Check every
// outstanding lease before attempting the new head, including expired leases.
export function scanOrder(rows:Ticket[]) {
  return rows.some(t=>t.phase==="sending") ?
    [...rows.filter(t=>t.phase==="sending"),...rows.filter(t=>t.phase!=="sending")] : rows;
}

export function mayDispatch(rows:Ticket[],target:Ticket) {
  return waiting(target) && !rows.some(t=>t.phase==="sending") &&
    rows.find(waiting)?.stamp===target.stamp;
}

export type QueueAction="pause"|"resume"|"first";
export function adjusted(rows:Ticket[],target:Ticket,action:QueueAction,now=Date.now()):Outgoing {
  const found=rows.find(t=>t.stamp===target.stamp && t.post.requestId===target.post.requestId);
  if (!found || found.phase!=="queued" || paused(found)!==(action==="resume")) throw new Changed();
  const {post,phase,created,position,attempt,due,resumeAt}=found;
  const base={post,phase,created,position,attempt,due,changed:now};
  if (action==="pause") return {...base,due:Number.MAX_SAFE_INTEGER,resumeAt:due};
  if (action==="resume") return {...base,due:resumeAt!};
  const head=rows.find(waiting);
  // A held item keeps its position on resume. A promotion must sort ahead of
  // held items as well, never tie them and fall back to a random request ID.
  const first=rows.find(t=>t.phase==="queued");
  if (action!=="first" || !first || !head || head===found || !Number.isSafeInteger(rank(first)-1)) throw new Changed();
  return {...base,position:rank(first)-1};
}

// Compare all slots inside the write transaction, just as for a send lease.
// A competing preflight, sender, cancellation or reorder invalidates this edit.
export async function adjustTicket(scope:DeliveryScope,t:Ticket,action:QueueAction) {
  const rows=await records(scope);
  return storeTicket(scope,adjusted(rows,t,action),t,rows);
}
export const isPending = (entry:Outgoing) => entry.phase!=="delivered";

export function transition(previous:Outgoing, next:Phase, now=Date.now()):Outgoing {
  const allowed:Record<Phase,Phase[]>={
    queued:["sending","queued","dead","delivered"],
    sending:["delivered","failed"], failed:["delivered"], dead:["queued","delivered"], delivered:[]
  };
  if (!allowed[previous.phase].includes(next) || paused(previous) && next!=="delivered") throw new Changed();
  const attempt=previous.phase==="dead" ? 0 :
    previous.attempt+Number(previous.phase==="queued" && (next==="queued" || next==="dead"));
  // A failed *connection check* is known not to have sent any message. After an
  // attempted POST only lookup or explicit reconciliation is permitted.
  const phase=next==="queued" && attempt>=4 ? "dead" : next;
  const due=phase==="queued" ? now+([0,2000,6000,15000][attempt] ?? 0) :
    phase==="sending" ? now+30000 : phase==="failed" ? now+45000 : 0;
  const {room,requestId,mode,kind,title,people,revision}=previous.post;
  const post = phase==="delivered" ? {room,requestId,mode,kind,title,people,revision,text:"",to:null,quote:null} : previous.post;
  return {post,phase,created:previous.created,position:previous.position,changed:now,attempt,due};
}

function open():Promise<IDBDatabase> {
  return new Promise((resolve,reject)=>{
    const req=indexedDB.open(name,1);
    req.onupgradeneeded=()=>req.result.createObjectStore(table,{keyPath:"id"});
    req.onsuccess=()=>resolve(req.result);
    req.onerror=()=>reject(req.error);
  });
}

function transaction<T>(db:IDBDatabase, mode:IDBTransactionMode,
                        run:(store:IDBObjectStore,done:(result:T)=>void,conflict:()=>void)=>void) {
  return new Promise<T>((resolve,reject)=>{
    const txn=db.transaction(table,mode,{durability:mode==="readwrite" ? "strict" : "default"});
    let out:T, stale=false;
    txn.oncomplete=()=>resolve(out);
    txn.onabort=()=>reject(stale ? new Changed() : txn.error);
    run(txn.objectStore(table),result=>{out=result;},()=>{stale=true;txn.abort();});
  });
}

const aad=(id:string,version:string)=>encoder.encode(name+"\n"+id+"\n"+version);
async function seal(scope:DeliveryScope,id:string,item:unknown,touched:number):Promise<Sealed> {
  const version=stamp(), iv=crypto.getRandomValues(new Uint8Array(12));
  const encrypted=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:aad(id,version)},
    scope.key,encoder.encode(JSON.stringify(item)));
  return {id,iv,encrypted,stamp:version,touched};
}

async function unseal(scope:DeliveryScope, row:Sealed):Promise<Ticket|Returned> {
  const plain=await crypto.subtle.decrypt({name:"AES-GCM",iv:row.iv,additionalData:aad(row.id,row.stamp)},
    scope.key,row.encrypted);
  const item:Outgoing|Returned=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(plain));
  if ("requestId" in item) {
    if (returnId(scope,item.requestId)!==row.id || (item.kept &&
        (item.kept.requestId!==item.requestId || item.kept.room!==item.room))) throw new Changed();
    return {...item,stamp:row.stamp};
  }
  if (!Object.hasOwn(phaseText,item.phase) || row.id!==slot(scope.box,item.post.room) ||
      (item.resumeAt!==undefined && (!paused(item) || !Number.isSafeInteger(item.resumeAt) ||
        item.resumeAt<0 || item.due!==Number.MAX_SAFE_INTEGER))) throw new Changed();
  return {...item,stamp:row.stamp};
}

export async function readJournal(scope:DeliveryScope) {
  const db=await open();
  try {
    const sealed=await transaction<Sealed[]>(db,"readonly",(store,done)=>{
      const req=store.getAll(range(scope.box));
      req.onsuccess=()=>done(req.result);
    });
    const items=await Promise.all(sealed.map(row=>unseal(scope,row)));
    const active:Ticket[]=[],returned:Returned[]=[];
    for (const item of items) {
      if ("requestId" in item) returned.push(item); else active.push(item);
    }
    return {active:active.sort(byPosition),returned:returned.sort((a,b)=>b.at-a.at)};
  } finally { db.close(); }
}

export async function records(scope:DeliveryScope) {
  return (await readJournal(scope)).active;
}

// WebCrypto runs outside IDB transactions. Recheck *all* active slot versions
// in the same transaction as an enqueue or POST lease. An older delayed room
// therefore cannot be overtaken by a second tab, even across a clock rollback.
export async function writeTicket(scope:DeliveryScope, item:Outgoing, prior?:Ticket):Promise<Ticket> {
  const enqueue=item.phase==="queued" && prior?.phase!=="queued";
  if (!enqueue && item.phase!=="sending") return storeTicket(scope,item,prior);
  for (let n=0;n<5;n++) {
    const rows=await records(scope);
    if (rows.find(t=>t.post.room===item.post.room)?.stamp!==prior?.stamp) throw new Changed();
    if (enqueue) item={...item,position:rows.reduce((p,t)=>Math.max(p,rank(t)),0)+1};
    else if (!prior || !mayDispatch(rows,prior)) throw new Waiting();
    try { return await storeTicket(scope,item,prior,rows); }
    catch(e) { if (!(e instanceof Changed)) throw e; }
  }
  throw new Changed();
}

async function storeTicket(scope:DeliveryScope,item:Outgoing,prior?:Ticket,rows?:Ticket[]):Promise<Ticket> {
  const id=slot(scope.box,item.post.room);
  const row=await seal(scope,id,item,item.changed);
  const db=await open();
  try {
    // Encrypted receipts are not in the send queue and do not affect FIFO.
    await transaction<void>(db,"readwrite",(store,done,conflict)=>{
      if (rows) {
        const expected=new Map(rows.map(t=>[slot(scope.box,t.post.room),t.stamp]));
        const all=store.getAll(range(scope.box));
        all.onsuccess=()=>{
          for (const entry of all.result as Sealed[]) {
            if (entry.id.startsWith(scope.box+".return.")) continue;
            if (expected.get(entry.id)!==entry.stamp) return conflict();
            expected.delete(entry.id);
          }
          if (expected.size) return conflict();
          store.put(row);
          done();
        };
        return;
      }
      const req=store.get(id);
      req.onsuccess=()=>{
        if (req.result?.stamp!==prior?.stamp) return conflict();
        store.put(row);
        done();
      };
    });
    return {...item,stamp:row.stamp};
  } finally { db.close(); }
}

export async function releaseTicket(scope:DeliveryScope, previous:Ticket,keep=true) {
  const {room,requestId}=previous.post, at=Date.now();
  const receipt=await seal(scope,returnId(scope,requestId),{
    room,requestId,at,kept:keep ? previous.post : undefined},at);
  const db=await open();
  try {
    await transaction<void>(db,"readwrite",(store,done,conflict)=>{
      const req=store.get(slot(scope.box,previous.post.room));
      req.onsuccess=()=>{
        if (!req.result) return done();
        if (req.result.stamp!==previous.stamp) return conflict();
        // Either both writes commit, or the old ticket remains available.
        store.add(receipt);store.delete(req.result.id);done();
      };
    });
  } finally { db.close(); }
}

export async function forgetCopy(scope:DeliveryScope, previous:Returned) {
  const {room,requestId,at}=previous;
  const marker=await seal(scope,returnId(scope,requestId),{room,requestId,at},at);
  const db=await open();
  try {
    await transaction<void>(db,"readwrite",(store,done,conflict)=>{
      const req=store.get(marker.id);
      req.onsuccess=()=>{
        if (req.result?.stamp!==previous.stamp) return conflict();
        // Keep a minimal marker. A suspended sibling can still match its pending id.
        store.put(marker);done();
      };
    });
  } finally { db.close(); }
}

export async function discardScope(box:string) {
  const db=await open();
  try {
    await transaction<void>(db,"readwrite",(store,done)=>{
      store.delete(range(box)); done();
    });
  } finally { db.close(); }
}

export async function pruneExpired(scope:DeliveryScope) {
  const db=await open();
  try {
    const cutoff=Date.now()-aliveFor;
    await transaction<void>(db,"readwrite",(store,done)=>{
      const req=store.openCursor();
      req.onsuccess=()=>{
        const current=req.result;
        if (!current) return done();
        const row:Sealed=current.value;
        if (!row.id.startsWith(scope.box+".") && row.touched<cutoff) current.delete();
        current.continue();
      };
    });
  } finally { db.close(); }
}
