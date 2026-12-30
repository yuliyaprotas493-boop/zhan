import {clientStatus,effective,hooks,readInbox,setup,snippet,startup,type Entry} from "./approvalGuide.ts";

function check(value:unknown,note:string) {
  if (!value) throw Error("审批接入检查失败 · "+note);
}
const kit="/home/本机 工作台",box="/home/O'Brien/approval-inbox";
check(hooks.length===7 && startup.includes("--local-approvals"),"仅个人空间显式开启");
for (const hook of hooks) {
  const content=snippet(hook,kit,box);
  check(content && content.includes("CONSOLE_V9_DENY_ONLY=1") && content.includes("CONSOLE_HOOK_INBOX="),hook);
  if(hook==="opencode") {
    check(content?.split("\n").length===2 && setup[hook].file.endsWith(".mjs"),"OpenCode 只列两个变量");
    continue;
  }
  const entry=JSON.parse(content!);
  const {command,type,timeout}=entry.hooks[0];
  check(type==="command" && command.includes(" -IB '") && command.endsWith("hook_receiver.py' "+hook),hook);
  check(command.includes("O'\\''Brien"),"单引号路径");
  check(entry.hooks.length===1 && !command.includes("--apply"),"不生成安装或写配置命令");
  check(hook==="gemini" ? timeout===320000 && entry.matcher==="run_shell_command|write_file|replace" :
    entry.matcher==="" && setup[hook].at.endsWith("PermissionRequest"),"事件及时间单位");
}
check(setup.zcode.at==="hooks.events.PermissionRequest","ZCode 事件层级");
for (const invalid of ["", "/", "目录", "/home/../目录", "/work//box", "/x\ny", "/work/", "/\u202edir"]) {
  check(!snippet("codex",invalid,box),"路径无效");
}
check(!snippet("opencode",kit,"/home/ordinary"),"不是工作台收件箱");

const record:Entry={id:"a".repeat(64),agent:"codex",kind:"permission",state:"pending",createdAtMs:50,expiresAtMs:100};
const base={version:1,actionAllowed:false,liveDispatch:false,truncated:false,incomplete:false,enabled:true,rows:[]};
check(clientStatus("codex").label==="待核对","未读");
check(clientStatus("codex",readInbox({...base,enabled:false})).label==="未开启收件","关闭");
check(clientStatus("codex",readInbox(base)).label==="暂无记录","已启用空库");
check(clientStatus("codex",readInbox({...base,incomplete:true})).label==="记录未核全","不完整");
check(clientStatus("minimax",readInbox(base)).label==="无审批插件","MiniMax 仅 ACP");
check(clientStatus("gemini",readInbox({...base,rows:[record]})).label==="暂无记录","不能串家");
check(effective(record,99).state==="pending" && effective(record,100).state==="expired","申请截止");
check(effective({...record,state:"sent"},100).state==="unconfirmed","写入不等于回执");
check(effective({...record,state:"archived"},100).state==="archived","归档保留");
for (const row of [{...record,kind:"question"},{...record,agent:"opencode-acp"},{...record,state:"allowed"}]) {
  let blocked=false;
  try {readInbox({...base,rows:[row]});} catch {blocked=true;}
  check(blocked,"拒绝错误操作状态");
}
for (const invalid of [{enabled:false,rows:[record]},{liveDispatch:true},{actionAllowed:true},{rows:[record,record]}]) {
  let blocked=false;
  try {readInbox({...base,...invalid});} catch {blocked=true;}
  check(blocked,"拒绝不一致的回执");
}

const line={agent:"codex",pending:48,sent:0,archived:0,other:0,expired:0,unconfirmed:0,native:0};
const hidden={...line,agent:"gemini",pending:1};
const rows=Array.from({length:48},(_,i)=>({...record,id:i.toString(16).padStart(64,"0")}));
const breakdown={total:49,pending:49,nextExpiry:99,scanLimited:false,agents:[line,hidden]};
const page={...base,truncated:true,rows,breakdown};
const all=readInbox(page);
check(clientStatus("codex",all).label==="待核对 48 条","本页48条");
check(clientStatus("gemini",all).label==="待核对 1 条" && !clientStatus("gemini",all).row,
      "页外线路仅可看数量");
check(clientStatus("qoder",all).label==="暂无记录","明细分页不等于扫描未核全");
const archived={...hidden,pending:0,archived:1};
const history=readInbox({...page,breakdown:{...breakdown,pending:48,nextExpiry:100,agents:[line,archived]}});
check(clientStatus("gemini",history).label==="另有 1 条记录","本页外的归档仍可见");
const partial=readInbox({...page,breakdown:{...breakdown,scanLimited:true}});
check(clientStatus("qoder",partial).label==="记录未核全","只报告已扫描范围");
for (const info of [null,{...breakdown,agents:[line,line]},{...breakdown,agents:[line,{...hidden,agent:"other"}]},
  {...breakdown,total:48},{...breakdown,pending:48},{...breakdown,nextExpiry:null},{...breakdown,nextExpiry:101},
  {...breakdown,sessionId:"private"},{...breakdown,agents:[line,{...hidden,agent:"opencode-acp"}]},
  {...breakdown,agents:[{...line,pending:47},{...hidden,pending:2}]},
  {...breakdown,agents:[line,{...hidden,detail:"private"}]},{...breakdown,agents:[line,{...hidden,pending:-1}]}]) {
  let blocked=false;
  try {readInbox({...page,breakdown:info});} catch {blocked=true;}
  check(blocked,"拒绝与本页不一致或越界的统计");
}
console.log("审批线路、截断前数量、歧义和原件权限边界通过。");
