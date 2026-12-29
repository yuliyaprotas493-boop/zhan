import {parseEvidence,verifyFile,readFileParts} from "./orcaEvidence.ts";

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
if (await verifyFile(body,data.snapshot,0,file)!=="正文\n<em>测试</em>") throw Error("未保留原件");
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
if (result!==text || calls!==2 || seen.join()!==[boundary,bytes.length].join()) throw Error("附件未逐批还原");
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
