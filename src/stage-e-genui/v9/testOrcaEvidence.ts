import {parseEvidence,verifyFile,readFileParts,inspectCopy,copyName,readCopyFile} from "./orcaEvidence.ts";

const now=Date.now();
const step={seat:"bing.1",action:"research",state:"ready",revision:1,depends:[],repairs:0};
const data={version:1,actionAllowed:false,connected:true,snapshot:"1".repeat(64),at:now,expires:now+60000,
  phase:"ready",planRevision:1,dispatchCount:0,steps:[step],files:[]};
if (!parseEvidence(data).connected) throw Error("无法读取未完成步骤");
async function reject(fn:()=>unknown) {
  try { await fn(); } catch {return;}
  throw Error("错误的导出记录应拒绝");
}
for (const update of [{actionAllowed:true},{expires:now},{steps:[{...step,state:"accepted"}]},
  {steps:[{...step,delivery:{}}]}, {phase:"user_accepted"},{files:[{step:0}]},{steps:[{...step,depends:[0]}]},
  {steps:[{...step,returns:[]}]},{steps:[{...step,returns:[{}]}]}]) {
  await reject(()=>parseEvidence({...data,...update}));
}
const raw=new TextEncoder().encode("正文\n<em>测试</em>");
const hash=await crypto.subtle.digest("SHA-256",raw);
const file={kind:"md" as const,step:0,revision:2,outputDigest:"2".repeat(64),size:raw.length,
  sha256:Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("")};
const body={...data,...file,file:0,base64:btoa(String.fromCharCode(...raw))};
if ((await verifyFile(body,data.snapshot,0,file)).content!=="正文\n<em>测试</em>") throw Error("未保留原件");
for (const update of [{file:1},{revision:3},{outputDigest:"3".repeat(64)},{snapshot:"4".repeat(64)},
  {base64:"AAAA"+body.base64.slice(4)},{size:0},{connected:false}]) {
  await reject(()=>verifyFile({...body,...update},data.snapshot,0,file));
}

// Transport-only checks. No review or completed task is supplied.
const scope={snapshot:data.snapshot,expires:data.expires,source:"a".repeat(64)};
const chunk=48*1024;
const boundary=16*chunk;
const text="字".repeat(boundary/3-1)+"甲乙";
const bytes=new TextEncoder().encode(text);
async function digest(b:Uint8Array<ArrayBuffer>) {
  const hash=await crypto.subtle.digest("SHA-256",b);
  return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,"0")).join("");
}
const info={...file,size:bytes.length,sha256:await digest(bytes)};
const parts=[];
for(let offset=0;offset<bytes.length;offset+=chunk) {
  const slice=bytes.slice(offset,offset+chunk);
  parts.push({offset,next:offset<boundary ? offset+chunk : null,
    sha256:await digest(slice),base64:btoa(String.fromCharCode(...slice))});
}
const first={...scope,...info,version:1,actionAllowed:false,connected:true,file:0,parts:parts.slice(0,16)};
const tail={...first,parts:parts.slice(16)};
const controller=new AbortController();
let calls=0;
const seen:number[]=[];
const result=await readFileParts(async body=>{
  const b=body as typeof scope & {offset:number;file:number;sha256:string};
  if (b.file!==0 || b.snapshot!==scope.snapshot || b.source!==scope.source || b.sha256!==info.sha256 ||
    b.offset!==calls++*boundary) throw Error("分块请求未绑定原件");
  return b.offset===0 ? first : tail;
},scope,0,info,controller.signal,n=>seen.push(n));
if (result.content!==text || await digest(new Uint8Array(await result.original.arrayBuffer()))!==info.sha256 ||
  calls!==2 || seen.join()!==[boundary,bytes.length].join()) throw Error("附件未逐批还原");
for (const update of [{parts:[]},{parts:first.parts.slice(1)},{parts:parts.slice(1)},
  ...[{offset:chunk},{next:null},{base64:"AAAA"},{sha256:"0".repeat(64)}].map(change=>({
    parts:[{...parts[0],...change},...first.parts.slice(1)]}))]) {
  await reject(()=>readFileParts(async()=>({...first,...update}),scope,0,info,controller.signal,()=>{}));
}
for (const update of [{source:"b".repeat(64)},{snapshot:"2".repeat(64)},{revision:3},
  {parts:[{...parts[16],next:bytes.length}]},{parts:[{...parts[16],base64:"YWJj",
    sha256:await digest(new TextEncoder().encode("abc"))}]}]) {
  let index=0;
  await reject(()=>readFileParts(async()=>index++ ? {...tail,...update} : first,scope,0,info,controller.signal,()=>{}));
}
let attempts=0;
await reject(()=>readFileParts(async()=>{attempts++; return first;},scope,0,info,controller.signal,()=>controller.abort()));
await reject(()=>readFileParts(async()=>{attempts++; return first;},{...scope,expires:now},0,info,new AbortController().signal,()=>{}));
if (attempts!==1) throw Error("过期或取消后继续读取");

// Check transport and original bytes in isolation, without creating a review.
const signal=new AbortController().signal;
const packet=new File([JSON.stringify(step)],copyName);
const snapshot=await digest(new Uint8Array(await packet.arrayBuffer()));
const projection={...data,snapshot,source:scope.source,mode:"copy" as const};
let sent=0;
const inspect=async (input:unknown)=>{
  sent++;
  const b=input as {op:string;name:string;snapshot:string;size:number;data:string};
  if (b.op!=="inspect" || b.snapshot!==snapshot || b.name!==copyName || b.size!==packet.size ||
    atob(b.data)!==await packet.text()) throw Error("未核对选中的同一份文件");
  return projection;
};
for (const input of [new File([] ,copyName),new File([packet],"wrong.json")])
  await reject(()=>inspectCopy(inspect,input,snapshot,signal));
await reject(()=>inspectCopy(inspect,packet,"0".repeat(64),signal));
await reject(()=>inspectCopy(inspect,packet,snapshot,controller.signal));
if (sent) throw Error("摘要未核对前提交了文件");
const checked=await inspectCopy(inspect,packet,snapshot,signal);
for (const change of [{mode:undefined},{snapshot:data.snapshot},{source:""},{connected:false}])
  await reject(()=>inspectCopy(async()=>({...projection,...change}),packet,snapshot,signal));
const utf8=new TextEncoder().encode("\ufeff原始字节\r\n");
const original={...file,sha256:await digest(utf8),size:utf8.length};
const reply={...projection,...original,file:0,base64:btoa(String.fromCharCode(...utf8))};
const transport={...checked,files:[original]};
const loaded=await readCopyFile(async b=>{
  const req=b as typeof reply;
  if (req.source!==checked.source || req.file!==0 || req.sha256!==original.sha256) throw Error("请求与附件不符");
  return reply;
},packet,transport,0,signal);
if (loaded.content!=="原始字节\r\n" || await digest(new Uint8Array(await loaded.original.arrayBuffer()))!==original.sha256)
  throw Error("下载时改动了字节顺序标记或换行");
for (const change of [{source:"b".repeat(64)},{mode:undefined},{snapshot:data.snapshot},{revision:3},{file:1}])
  await reject(()=>readCopyFile(async()=>({...reply,...change}),packet,transport,0,signal));
