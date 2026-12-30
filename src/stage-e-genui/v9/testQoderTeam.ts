/** Sanitized contracts only. No account or query. */
import {teamReport} from "./qoderTeam.ts";
const plan={window:"plan",used:0.1,total:1};
const resource={window:"resource",used:0.2,total:2};
const total={window:"total",used:0.3,total:3};
const shared={window:"shared",used:8,unlimited:true};
const provider={provider:"qoder-team",ok:true,status:"ok",period_start:"2026-03-01T00:00:00+00:00",
  period_end:"2026-04-01T00:00:00+00:00",lanes:[plan,resource,total,shared]};
const valid={schema:"zhan.qoder-team/v1",stale:true,fetched_at:null,providers:[provider],pending:{}};
const raw=(v:unknown)=>new File([typeof v==="string"?v:JSON.stringify(v)],"qoder-team.json");
const rows=(await teamReport(raw(valid))).rows;
if (rows.length!==4 || !rows[3].value.includes("无上限") || rows[2].value.includes("剩余"))throw Error();
const blocked={...valid,providers:[{...provider,ok:false,status:"restricted",lanes:[]}],
  pending:{"qoder-team":"组织已限制该成员使用服务"}};
if((await teamReport(raw(blocked))).rows.length)throw Error();
for (const patch of [{stale:false},{fetched_at:"now"},{providers:[provider,provider]},{pending:blocked.pending},
  {userId:"HIDDEN"},...[{status:"restricted"},{provider:"qoder"},{ok:false},{period_end:provider.period_start},
   {lanes:[plan,total]},{lanes:[plan,resource,{...total,used:0.31}]},{lanes:[shared,plan,total]},
   {lanes:[plan,resource,total,{...shared,total:-1}]},{lanes:[plan,resource,total,{...shared,used:-1}]}]
   .map(v=>({providers:[{...provider,...v}]}))]) {
  let refused=false;
  try{await teamReport(raw({...valid,...patch}));}catch{refused=true;}
  if(!refused)throw Error("无效的组织额度被接受");
}
let duplicate=false;
try {await teamReport(raw(JSON.stringify(valid).replace('"stale":true','"stale":false,"stale":true')));}
catch {duplicate=true;}
if(!duplicate)throw Error();
console.log("PASS 组织与个人额度隔离，合计、无限、受限、重复字段与历史时效");
