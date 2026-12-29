import {parseEvidence,verifyFile} from "./orcaEvidence.ts";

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
  {steps:[{...step,delivery:{}}]}, {phase:"user_accepted"},{files:[{step:0}]},{steps:[{...step,depends:[0]}]}]) {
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
