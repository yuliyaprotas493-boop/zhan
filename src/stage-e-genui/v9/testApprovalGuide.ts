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
