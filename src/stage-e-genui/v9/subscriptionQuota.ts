import type { FundingRow } from "./fundingView";

export const platforms = {
  minimax:"MiniMax 国内版", "minimax-io":"MiniMax 国际版",
  glm:"GLM 国际版", "glm-cn":"GLM 国内版",
  "opencode-go":"OpenCode Go", qoder:"Qoder 国际版", "qoder-cn":"Qoder 国内版",
  kimi:"Kimi Code", zcode:"ZCode",
} as const;
export type Platform = keyof typeof platforms;
export const names = Object.keys(platforms) as Platform[];
export function requirement(source:Platform) {
  switch (source) {
    case "minimax": case "minimax-io": return "本区的 M Plan 或 Token Plan 订阅";
    case "glm": case "glm-cn": return "本区的 GLM Coding Plan 套餐";
    case "opencode-go": return "已开通 Go 套餐的账户";
    case "kimi": return "Kimi Code 套餐";
    case "qoder": case "qoder-cn": return "本区有权查看用量的个人账户";
    case "zcode": return "";
  }
}
export const notices = {
  unavailable:"本机没有可用的 Muse 连接器。可以在下方查看旧版快照。",
  pending_registration:"尚未登记此平台的授权。请在 Muse 中核对只读连接。",
  denied:"平台拒绝了本次查询。请核对地区、套餐和授权是否有效。",
  limited:"平台暂时限制查询次数，请稍后再查。",
  timeout:"未按时收到平台答复，已停止等待。未自动重试。",
  read_failed:"未能核对本次读数。请在平台的用量页确认。",
  expired:"读数已失效，请重新向平台查询。",
} as const;
type Reading = {
  source:Platform; checkedAt:number; status:"ok"|keyof typeof notices; expiresAt:number|null; rows:FundingRow[];
};
type View = {
  version:1; actionAllowed:false; liveDispatch:false; readAt:number;
  allowed:Platform[]; revision:string; running:Platform|null; readings:Reading[];
};
export type Change = {action:"read"|"clear"; source:Platform; expected:string};

const validDate=(date:number)=>Number.isSafeInteger(date) && date>0 && date<8.64e15;
function validRow(row:FundingRow,expires:number) {
  return row && [row.name,row.value,row.note].every(v=>typeof v==="string" && v.length<=192)
    && row.name.trim() && row.value.trim() && (row.at===null || validDate(row.at) && row.at>=expires);
}
function valid(item:Reading,view:View) {
  return item && view.allowed.includes(item.source) && item.source!==view.running
    && validDate(item.checkedAt) && item.checkedAt<=view.readAt && Array.isArray(item.rows)
    && (item.status==="ok" ? validDate(item.expiresAt) && item.expiresAt>view.readAt
      && item.expiresAt<=item.checkedAt+900000 && item.rows.length>0 && item.rows.length<=32
      && item.rows.every(row=>validRow(row,item.expiresAt))
      : typeof item.status==="string" && Object.hasOwn(notices,item.status) && item.expiresAt===null && !item.rows.length);
}
export function parseQuota(value:unknown,change?:Change):View {
  const view=value as View;
  if (view?.version!==1 || view.actionAllowed!==false || view.liveDispatch!==false || !validDate(view.readAt) ||
      typeof view.revision!=="string" || !/^[a-f0-9]{32}$/.test(view.revision) || !Array.isArray(view.allowed) ||
      !view.allowed.every(p=>names.includes(p) && p!=="zcode") || new Set(view.allowed).size!==view.allowed.length ||
      (view.running!==null && !view.allowed.includes(view.running)) || !Array.isArray(view.readings) ||
      view.readings.some(item=>!valid(item,view)) || new Set(view.readings.map(i=>i.source)).size!==view.readings.length ||
      change && (view.revision===change.expected || view.running || !view.allowed.includes(change.source) ||
        view.readings.some(item=>item.source===change.source)!==(change.action==="read")))
    throw Error("无法核对这次查询。");
  return view;
}

// MiniMax and GLM each occupy a single regional slot. The two Qoder
// installations are separate subscriptions in the original seven-source view.
export function sevenSources(allowed:readonly Platform[],preferred:Partial<Record<"minimax"|"glm",Platform>>={}) {
  function region(primary:"minimax"|"glm",second:Platform):Platform {
    const chosen=preferred[primary];
    if (chosen===primary || chosen===second) return chosen;
    return allowed.includes(second)&&!allowed.includes(primary)?second:primary;
  }
  return [region("minimax","minimax-io"),region("glm","glm-cn"),"opencode-go","qoder-cn","qoder","zcode","kimi"] as Platform[];
}

// Each POST still requires the previous revision, one startup grant and one named provider.
// Closing the panel prevents the next read, never retries or changes region.
export async function readSeries(view:View,sources:Platform[],read:(body:unknown)=>Promise<unknown>,
  current:()=>boolean,report:(view:View)=>void) {
  const single=(a:Platform,b:Platform)=>!(sources.includes(a)&&sources.includes(b));
  if(!sources.length || view.running || sources.length!==new Set(sources).size ||
    sources.some(s=>!view.allowed.includes(s)||s==="zcode") ||
    !single("minimax","minimax-io") || !single("glm","glm-cn")) throw Error();
  const scope=view.allowed.join();
  for(const source of sources) {
    if(!current())break;
    const change={action:"read",source,expected:view.revision} as const;
    const next=parseQuota(await read({op:"quota",...change}),change);
    if(next.allowed.join()!==scope) throw Error();
    report(next);
    view=next;
  }
}
