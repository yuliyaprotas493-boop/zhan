export const providers={
  "claude-code":"Claude",codex:"Codex",qoder:"Qoder","qoder-cn":"Qoder CN",
  zcode:"ZCode",gemini:"Gemini",opencode:"OpenCode","opencode-acp":"OpenCode ACP"
};
export const kinds={permission:"权限申请",question:"提问",plan:"方案"};
export const labels={pending:"待你核对",native:"请在原客户端核对",expired:"已过期",
  unconfirmed:"已到期，拒绝是否送达待核对",sent:"拒绝已写入，尚无插件归档回执",archived:"插件已归档拒绝",other:"已结束，拒绝结果待核对"};
export type Entry={id:string;agent:keyof typeof providers;kind:keyof typeof kinds;state:keyof typeof labels;
  createdAtMs:number;expiresAtMs:number};
export type Distribution={agent:Entry["agent"]}&Record<Entry["state"],number>;
export type Breakdown={total:number;pending:number;agents:Distribution[];nextExpiry:number|null;scanLimited:boolean};
export type Inbox={enabled:boolean;rows:Entry[];truncated:boolean;incomplete:boolean;breakdown?:Breakdown};
export const states=Object.keys(labels) as Entry["state"][];
export const countAll=(line:Distribution)=>states.reduce((total,key)=>total+line[key],0);
const count=(value:number)=>Number.isSafeInteger(value) && value>=0 && value<=3*256;

function validBreakdown(view:Inbox) {
  const value=view.breakdown;
  if (value===undefined) return true;
  if (!view.enabled || !value || typeof value!=="object" || Object.keys(value).length!==5 ||
      !count(value.total) || !count(value.pending) || typeof value.scanLimited!=="boolean" ||
      !Array.isArray(value.agents) || value.agents.length>Object.keys(providers).length ||
      view.truncated!==(value.total>48 || value.scanLimited) || view.rows.length!==Math.min(48,value.total))
    return false;
  const byAgent=new Map<string,Distribution>();
  let total=0,pending=0,active=0;
  for (const item of value.agents) {
    if (!item || typeof item.agent!=="string" || !Object.hasOwn(providers,item.agent) || byAgent.has(item.agent) ||
        Object.keys(item).length!==states.length+1 || !states.every(key=>count(item[key])) ||
        item.agent==="opencode-acp" && item.pending || !countAll(item)) return false;
    total+=countAll(item);
    pending+=item.pending;
    active+=item.pending+item.sent;
    byAgent.set(item.agent,{...item});
  }
  const due=value.nextExpiry;
  if (total!==value.total || pending!==value.pending ||
      (active ? !Number.isSafeInteger(due) || !due || due<=0 || due>=8640000000000000 : due!==null))
    return false;
  let first:number|null=null;
  for (const row of view.rows) {
    const item=byAgent.get(row.agent);
    if (!item || --item[row.state]<0) return false;
    if (row.state==="pending" || row.state==="sent") {
      active--;
      first=first===null ? row.expiresAtMs : Math.min(first,row.expiresAtMs);
    }
  }
  return Math.min(48,pending)===view.rows.filter(r=>r.state==="pending").length &&
    (active===0 ? first===due : first===null || due!==null && due<=first);
}

export function readInbox(data:Record<string,unknown>):Inbox {
  if(data?.version!==1 || data.actionAllowed!==false || data.liveDispatch!==false ||
      typeof data.enabled!=="boolean" || typeof data.truncated!=="boolean" || typeof data.incomplete!=="boolean" ||
      !Array.isArray(data.rows) || data.rows.length>48 || (!data.enabled && data.rows.length>0) ||
      new Set(data.rows.map(r=>r?.id)).size!==data.rows.length ||
      data.rows.some(r=>!r || typeof r.id!=="string" || !/^[0-9a-f]{64}$/.test(r.id) ||
        !Object.hasOwn(providers,r.agent) || !Object.hasOwn(kinds,r.kind) || !Object.hasOwn(labels,r.state) ||
        !Number.isSafeInteger(r.createdAtMs) || !Number.isSafeInteger(r.expiresAtMs) ||
        r.createdAtMs<=0 || r.createdAtMs>=r.expiresAtMs || r.expiresAtMs>=8640000000000000 ||
        r.state==="pending" && (r.kind!=="permission" || r.agent==="opencode-acp")) ||
      !validBreakdown(data as Inbox))
    throw new Error("插件回执无法核对，请回原客户端查看。");
  return data as Inbox;
}

export function effective(row:Entry,now:number):Entry {
  if (row.expiresAtMs>now) return row;
  if (row.state==="pending") return {...row,state:"expired"};
  if (row.state==="sent") return {...row,state:"unconfirmed"};
  return row;
}

export const hooks=["claude-code","codex","qoder","qoder-cn","zcode","gemini","opencode"] as const;
export type Hook=typeof hooks[number];
export const clients={...providers,minimax:"MiniMax"};
export type Client=keyof typeof clients;
type Setup={file:string;at:string;note:string};
export const setup:Record<Hook,Setup>={
  "claude-code":{file:"~/.claude/settings.json",at:"hooks.PermissionRequest",
    note:"在 Claude Code 的下一次会话核对权限申请。提问和方案仍在原客户端处理。"},
  codex:{file:"~/.codex/hooks.json",at:"hooks.PermissionRequest",
    note:"须由用户审核权限（approvals_reviewer=user）。在 Codex 的 Review hooks 核对命令。request_permissions 不走此事件。"},
  qoder:{file:"~/.qoder/settings.json",at:"hooks.PermissionRequest",
    note:"下一次会话生效。提问和退出方案模式不进入本机审批。"},
  "qoder-cn":{file:"~/.qoder-cn/settings.json",at:"hooks.PermissionRequest",
    note:"已设置 QODERCN_CONFIG_DIR 时用该目录下的 settings.json。下一次会话生效。"},
  zcode:{file:"~/.zcode/cli/config.json",at:"hooks.events.PermissionRequest",
    note:"核对 hooks.enabled 已启用。ZCode 的事件在 hooks.events 内，退出方案模式请回原客户端处理。"},
  gemini:{file:"~/.gemini/settings.json",at:"hooks.BeforeTool",
    note:"只处理执行命令、写文件和替换文本。已自动授权的会话不拦截，自动编辑模式不拦截写入。超时单位为毫秒。"},
  opencode:{file:"tools/console-approval-plugin.mjs",at:"permission.asked / permission.v2.asked",
    note:"仅适用于支持 setup、事件订阅与权限回复的 OpenCode v2。启动客户端前设置两项环境变量，加载安装包内原插件。表单留在原客户端处理。"}
};

// A receipt refers to one event. No event history can establish that a
// particular installation is online, authorized or still configured.
export function clientStatus(client:Client,view?:Inbox) {
  const rows=view?.rows.filter(r=>r.agent===client)??[];
  const pending=rows.filter(r=>r.state==="pending");
  const row=pending[0]??rows[0];
  const line=view?.breakdown?.agents.find(item=>item.agent===client);
  const count=line?.pending??pending.length;
  const partial=view?.breakdown ? view.breakdown.scanLimited || view.incomplete : view?.truncated || view?.incomplete;
  const label=client==="minimax" ? "无审批插件" : client==="opencode-acp" ? "原客户端处理" :
    !view ? "待核对" : !view.enabled ? "未开启收件" : count ? "待核对 "+count+" 条" :
    row ? labels[row.state] : line ? "另有 "+countAll(line)+" 条记录" : partial ? "记录未核全" : "暂无记录";
  return {label,row,line};
}

export const startup="./start.py start --local-approvals --browser";
export function absoluteFolder(path:string) {
  return path.length<=1024 && path.startsWith("/") && path.trim()===path &&
    !/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(path) &&
    path.slice(1).split("/").every(part=>part && part!=="." && part!=="..");
}
const quote=(s:string)=>"'"+s.replaceAll("'","'\\''")+"'";
// A single entry to merge into an existing event array. Never generate
// installation commands, an entire replacement settings file, or an approval.
export function snippet(agent:Hook,kit:string,box:string) {
  if (!absoluteFolder(kit) || !absoluteFolder(box) || !box.endsWith("/approval-inbox") || kit===box) return;
  const env=["CONSOLE_V9_DENY_ONLY=1","CONSOLE_HOOK_INBOX="+quote(box)];
  if (agent==="opencode") return env.map(item=>"export "+item).join("\n");
  const command=["env",...env,"CONSOLE_HOOK_HOLD_SEC=300","python3","-IB",quote(kit+"/tools/hook_receiver.py"),agent].join(" ");
  const gemini=agent==="gemini";
  return JSON.stringify({matcher:gemini?"run_shell_command|write_file|replace":"",
    hooks:[{type:"command",...gemini?{name:"console-approval"}:{},command,timeout:gemini?320000:86400}]},null,2);
}
