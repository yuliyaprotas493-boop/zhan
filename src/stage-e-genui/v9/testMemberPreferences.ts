import {engineSummary, historyText, preferences, type Preferences} from "./memberPreferences.ts";
import type {MembersClient} from "./membersClient.ts";

function check(value:unknown, message:string) {
  if (!value) throw new Error(message);
}

const actor="mem_"+"a".repeat(24);
const entry={revision:1,at:123,author:"owner",field:"answerDepth",text:"brief",previous:"auto",source:null} as const;
const engine={primary:"Qwen3-4B-Q4_K_M",enabled:true,remaining:1,backup:null};
const current={instruction:"先说结论",note:"私有笔记",answerDepth:"brief"} as const;
const page:Preferences={version:1,actionAllowed:false,actor,editable:true,stamp:"a".repeat(64),
  revision:1,current,engine,history:[entry],next:null};
const requestId=crypto.randomUUID();
let sent:unknown;
const client=(body:unknown)=>({rooms:{readTool:async (tool:string,query:unknown)=>{
  check(tool==="preferences","仅通过成员偏好接口读写");
  sent=query;
  return body;
}}}) as unknown as MembersClient;
const options={version:page.stamp,change:{field:"answerDepth",text:"brief"},requestId} as const;
const saved=await preferences(client(page),actor,options);
check(JSON.stringify(sent)===JSON.stringify({actor,...options}),"仅发送本次变更，笔记和指令不得随附");
check(saved.current.answerDepth==="brief" && historyText("answerDepth",entry.text)==="简洁" &&
  historyText("answerDepth",entry.previous)==="按需" && historyText("answerDepth","detailed")==="详细" &&
  historyText("note","auto")==="auto","仅在深度项显示对应文案");
check(engineSummary(engine).includes("剩 1 次") && engineSummary(engine).includes("无备用模型"),"共享额度和备用现状");
const off={...engine,enabled:false,remaining:0};
check(engineSummary(off).includes("未启用") && engineSummary({...off,primary:null}).includes("未接入") &&
  engineSummary({...engine,remaining:0}).includes("可先记笔记"),"未启用、未接入和额度耗尽的处置");
const readOnly=await preferences(client({...page,editable:false,engine:off}),actor);
check(!readOnly.editable && readOnly.current.answerDepth==="brief","停用保留已存偏好");
for (const invalid of [{actor:"other"},{actionAllowed:true},{current:{...current,answerDepth:"high"}},
  {current:{...current,answerDepth:"__proto__"}},{history:[{...entry,previous:"unknown"}]},
  {history:[{...entry,text:""}]},{history:[{...entry,field:"model"}]},{history:[{...entry,field:["note"]}]},
  {engine:null},{engine:{...engine,backup:"unavailable"}},{engine:{...engine,primary:"/home/private"}},
  {engine:{...engine,enabled:false}},{engine:{...engine,primary:null}},{engine:{...engine,remaining:-1}}]) {
  let rejected=false;
  try {await preferences(client({...page,...invalid}),actor);} catch {rejected=true;}
  check(rejected,"不得显示无法核对的成员、模型、深度和历史");
}
console.log("成员偏好、深度变更、版本、引擎状态和无效记录校验通过");

const code = "Qwen2.5-Coder-7B-Instruct-Q4_K_M";
const dual = {...page, current:{...current,modelRoute:"code-first"}, installed:[engine.primary],
  engine:{...engine,primary:code,backup:engine.primary}, selected:engine.primary,backupUsed:true,
  history:[{...entry,field:"modelRoute",text:"code-first",previous:"auto"}]};
const granted = await preferences(client(dual),actor);
check(engineSummary(granted.engine, granted.backupUsed).includes("将用备用模型"),"保留成员偏好并说明本次选择");
for (const altered of [{backupUsed:false},{selected:code},{installed:[code,code]},
    {engine:{...dual.engine,backup:"vendor"}},{current:{...current,modelRoute:"cloud"}}]) {
  let refused=false;
  try {await preferences(client({...dual,...altered}),actor);} catch {refused=true;}
  check(refused,"拒绝跨授权或与实际选择不一致的主备信息");
}
