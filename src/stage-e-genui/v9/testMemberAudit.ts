import { auditQuery, readAudit, type AuditRow } from "./memberAudit.ts";

function check(ok:unknown,reason:string) {
  if (!ok) throw new Error(reason);
}
function invalid(work:()=>unknown) {
  try { work(); } catch { return; }
  throw Error("无效审计数据未被拦下");
}

const actor="mem_"+"a".repeat(24), other="mem_"+"b".repeat(24);
const query=auditQuery({kind:"handoff",actor,date:"2026-12-24"});
check(query.start===+new Date("2026-12-24T00:00:00") && query.end===+new Date("2026-12-25T00:00:00"),
  "以本机日期边界分组");
const at=query.start!+1;
const row:AuditRow={at,cursor:[at,4,2],kind:"handoff",title:"交接负责人",by:"owner",
  detail:"话题记录第 2 条。",source:"journal",actor:other,others:[actor],room:crypto.randomUUID(),turn:null,topic:null};
const older:AuditRow={...row,cursor:[at,4,1]};
const page={version:1,actionAllowed:false,legacy:false,partial:false,rows:[row,older],next:older.cursor};
check(readAudit(page,query).next?.[2]===1,"同一时间同一来源按记录号翻页");
check(readAudit({...page,rows:[{...row,cursor:[at,3,5]}],next:null},{...query,before:older.cursor}).rows.length,
  "同一毫秒可跨来源");
for (const change of [{actor,others:[actor],kind:"work"},{by:"other"},{source:"other"},{others:[]},
  {room:"/private/folder"},{actor:"invalid"},{at:query.end,cursor:[query.end,5,1]},{turn:-1}]) {
  invalid(()=>readAudit({...page,rows:[{...row,...change}],next:null},query));
}
for (const bad of [{actionAllowed:true},{rows:[row,row]},{rows:[older,row]},{next:row.cursor},{next:[at,0,1]}])
  invalid(()=>readAudit({...page,...bad},query));
invalid(()=>readAudit(page,{...query,before:row.cursor}));
invalid(()=>readAudit({...page,rows:[{...row,kind:"channel"}],next:null},{}));
invalid(()=>auditQuery({kind:"",actor:"unknown",date:""}));
invalid(()=>auditQuery({kind:"",actor:"",date:"2026-02-30"}));
check(!Object.keys(auditQuery({kind:"",actor:"",date:""})).length,"默认不限制日期");
const approval:AuditRow={...row,actor:null,others:[],room:null,kind:"approval",source:"inbox",
  title:"Codex · 写入拒绝决定",detail:"是否送达需核对插件回执。",cursor:[at,15,4]};
const receipt:AuditRow={...approval,title:"Codex · 核对拒绝回执",by:"system",cursor:[at,16,4]};
const observation:AuditRow={...approval,kind:"inspection",source:"session",title:"费用 · 巡检变化",
  detail:"从「无法读取」变为「正常」。",by:"system",cursor:[at,17,2]};
const history={...page,inbox:true,rows:[observation,receipt,approval],next:approval.cursor};
check(readAudit(history,{}).rows.length===3,"同毫秒的巡检、插件回执和拒绝决定分别列出");
check(auditQuery({kind:"inspection",actor:"",date:""}).kind==="inspection","按巡检类型查询");
invalid(()=>readAudit({...history,inbox:false},{}));
invalid(()=>readAudit(history,{actor}));
for (const change of [{actor},{others:[actor]},{room:crypto.randomUUID()},{by:"system"},
  {source:"journal"},{kind:"work"},{cursor:[at,17,4]}]) {
  invalid(()=>readAudit({...history,rows:[{...approval,...change}],next:null},{}));
}
for (const change of [{source:"inbox"},{by:"owner"},{cursor:[at,16,2]},{actor}]) {
  invalid(()=>readAudit({...history,rows:[{...observation,...change}],next:null},{}));
}
console.log("审计日期、按人筛选、审批与巡检来源、同毫秒游标校验通过");
