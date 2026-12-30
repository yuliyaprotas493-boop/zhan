import {names,parseQuota,requirement} from "./subscriptionQuota.ts";
const at=Date.UTC(2026,11,30);
const row={name:"5 小时",value:"剩余 0%",note:"重置时间",at:at+20000};
const item={source:"minimax",status:"ok",checkedAt:at-100,expiresAt:at+20000,rows:[row]};
const view={version:1,actionAllowed:false,liveDispatch:false,readAt:at,
  allowed:["minimax","glm-cn"],running:null,readings:[item],revision:"f".repeat(32)};
const read={action:"read",source:"minimax",expected:"b".repeat(32)} as const;
const empty={...view,readings:[]};
if (parseQuota(view,read).readings[0].rows[0].value!=="剩余 0%") throw Error("零额度丢失");
parseQuota({...empty,allowed:[]});
parseQuota({...empty,running:"glm-cn"});
parseQuota(empty,{...read,action:"clear"});
for(const source of names) if(!requirement(source) && source!=="zcode") throw Error("未说明授权范围");
for(const status of ["denied","limited","expired","unavailable","pending_registration","read_failed","timeout"])
  parseQuota({...view,readings:[{...item,status,rows:[],expiresAt:null}]},read);
function rejected(run:()=>unknown) {
  try {run();} catch {return;}
  throw Error("来源、授权或读数不符时应拒绝");
}
for(const bad of [null,{...view,actionAllowed:true},{...view,liveDispatch:true},{...view,allowed:["zcode"]},
  {...view,allowed:["minimax","minimax"]},{...view,readings:[item,item]},{...view,running:"minimax"},
  {...view,running:"glm"},{...view,revision:""}]) rejected(()=>parseQuota(bad));
for(const bad of [{status:"denied"},{status:"expired",expiresAt:null},{rows:[]},{checkedAt:at+1},
  {expiresAt:at},{expiresAt:at+900001},{source:"glm"},{rows:[{...row,at:at-1}]},{rows:[{...row,value:0}]}])
  rejected(()=>parseQuota({...view,readings:[{...item,...bad}]}));
rejected(()=>parseQuota(view,{...read,source:"glm-cn"}));
rejected(()=>parseQuota(view,{...read,expected:view.revision}));
rejected(()=>parseQuota(view,{...read,action:"clear"}));
rejected(()=>parseQuota(empty,read));
console.log("PASS 订阅平台授权、窗口过期、刷新来源与未通时隐藏读数");

const {readSeries,sevenSources}=await import("./subscriptionQuota.ts");
const initial=parseQuota(view);
const seven=sevenSources(initial.allowed);
if(seven.join()!=="minimax,glm-cn,opencode-go,qoder-cn,qoder,zcode,kimi" ||
   sevenSources(initial.allowed,{minimax:"minimax-io",glm:"glm"})[0]!=="minimax-io")throw Error();
const allowed=seven.filter(n=>initial.allowed.includes(n));
const after={...view,revision:"c".repeat(32)};
const last={...after,revision:"a".repeat(32),readings:[item,
  {source:"glm-cn",checkedAt:at,status:"pending_registration",expiresAt:null,rows:[]}]};
const asked:unknown[]=[];
const once=async (body:unknown)=>{asked.push(body);return asked.length===1?after:last;};
let count=0;
await readSeries(initial,allowed,once,()=>true,()=>count++);
if(count!==2 || JSON.stringify(asked)!==JSON.stringify([
  {op:"quota",action:"read",source:"minimax",expected:view.revision},
  {op:"quota",action:"read",source:"glm-cn",expected:after.revision}]))throw Error();
asked.length=0;
await readSeries(initial,allowed,once,()=>!asked.length,()=>{});
if(asked.length!==1)throw Error("取消后仍继续查询");
for(const targets of [seven,[allowed[0],allowed[0]],[]]) {
  let failed=false;
  try {await readSeries(initial,targets,once,()=>true,()=>{});}catch {failed=true;}
  if(!failed || asked.length!==1)throw Error("未授权项被查询");
}
let changes=0;
try {await readSeries(initial,allowed,async()=>{changes++;return {...after,allowed:["minimax"]};},()=>true,()=>{});} catch {}
if(changes!==1)throw Error("权限变化后仍继续查询");
console.log("PASS 七项来源、两区不串读、零值、未登记、停止和权限变化");
