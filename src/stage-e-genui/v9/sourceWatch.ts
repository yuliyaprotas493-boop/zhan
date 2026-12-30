import {decode} from "./externalIntake.ts";

export const stateLabels = {
  current:"时间正常", missing:"未提供", interrupted:"中断", failed:"上游报告失败", invalid:"无法读取",
  future:"时钟待核对", stale:"已过期", unknown:"时效待核对", warning:"请核对",
};
export const searchLabels = {
  ok:"上次搜查成功", nochange:"上次没有变化", error:"上次搜查失败", never:"尚未搜查",
  unknown:"状态待核对", future:"时钟待核对", stale:"已过期",
};
export const changes = {new_entry:"新增条目",page_changed:"页面变化",hub_push:"收到推送",unknown:"类型待核对"};
export const failureHints = {
  access:"来源要求身份验证或拒绝访问。请核对采集端的访问权限。",
  missing:"来源地址不存在或已移除。请核对采集端配置的地址。",
  rate:"请求过于频繁。请等待下一次查验，或在采集端调低频率。",
  server:"来源服务报错。请稍后查看采集端是否恢复。",
  request:"来源未接受请求。请核对采集端的请求设置。",
  timeout:"请求超时。请核对采集端网络和来源的响应情况。",
  other:"无法从明细确认失败原因。请在采集端核对最近一次报错。",
};
export const lineNames = {
  collector:"采集器",quota:"额度",orca:"Orca 派活",infra:"基础设施",cost:"费用",context:"上下文",
  queue:"消息队列",backup:"备份",sse:"实时推送",freshness:"新鲜度探针",
};
export const lineStates = {
  ok:"通过",unknown:"状态待核对",review:"需核对",failed:"未通过",BACKOFF:"等待重试",
  HEALING:"修复中",FATAL:"已停止自动重试",
};
export const levels = {ok:"通过", warn:"提醒", alarm:"异常"};
export const fiveFiles={
  sessions:["会话原件","工作目录 / orca-trial","sessions-live.json"],
  feed:["动态","工作目录","u05-space-feed.json"],
  mirror:["会话副本","数据目录","sessions-live.json"],
  snapshot:["总览快照","数据目录","console-snapshot.json"],
  published:["已发布快照","发布目录","console-snapshot.json"],
} as const;
export type Stage=keyof typeof fiveFiles;
export const stageNames=Object.keys(fiveFiles) as Stage[];
export const fiveChecks={
  sessions:"会话原件",feed:"动态",mirror:"会话副本",snapshot:"总览快照",published:"已发布快照",
  sessionsFormat:"会话格式", runningConsistency:"会话和动态人数", snapshotConsistency:"快照人数",
  mirrorConsistency:"副本同步", runningUnknown:"部分运行人数未提供", writerUnverified:"采集进程数量与身份未核对",
} as const;
type ProbeCheck={name:keyof typeof fiveChecks;level:keyof typeof levels;ageSec?:number};
export type FiveReport={
  schema:"freshness-probe/v1";scope:"local-five/v1";at:string;level:"warn"|"alarm";maxAgeSec:120;
  checks:ProbeCheck[];running:Record<"sessions"|"feed"|"snapshot",number|null>;
};

function fiveRequire(ok:unknown):asserts ok {
  if (!ok) throw Error("无法核对这五份快照。");
}

function record(value:unknown):Record<string,unknown> {
  return value && typeof value==="object" && !Array.isArray(value) ? value as Record<string,unknown> : {};
}

function generation(value:unknown) {
  if (typeof value!=="string" || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value)) return false;
  const day=value.slice(0,10);
  return +day.slice(0,4)>0 && Number.isFinite(Date.parse(value)) && new Date(day).toISOString().slice(0,10)===day;
}

export function projectFive(stage:Stage, text:string) {
  const raw=decode(text);
  fiveRequire(raw && typeof raw==="object" && !Array.isArray(raw));
  const doc=record(raw), sample:Record<string,unknown>={};
  for (const key of stage==="feed" ? ["updatedAt","generatedAt"] : ["generatedAt"]) {
    if (generation(doc[key])) {sample[key]=doc[key];break;}
  }
  const counters=(group:string,keys:string[])=>{
    const src=record(doc[group]), nums:Record<string,number>={};
    for (const key of keys) {
      const n=src[key];
      if (typeof n==="number" && count(n)) nums[key]=n;
    }
    if (Object.keys(nums).length) sample[group]=nums;
  };
  if (stage==="sessions") counters("counts",["running","active","unverified"]);
  if (stage==="feed") counters("dataStatus",["running"]);
  if (stage==="snapshot") counters("working",["sessionsRunning"]);
  return sample;
}

// Downloads are limited to the same fixed schema as the bundled local tool.
export function parseFive(raw:unknown):FiveReport {
  const v=raw as {version:number;actionAllowed:boolean;liveDispatch:boolean;report:FiveReport};
  const r=v?.report;
  fiveRequire(v?.version===1 && v.actionAllowed===false && v.liveDispatch===false &&
    r?.schema==="freshness-probe/v1" && r.scope==="local-five/v1" && r.maxAgeSec===120 &&
    Object.keys(r).length===7 && generation(r.at) && r.at.endsWith("Z") && r.at.length===20 &&
    r.running && Object.keys(r.running).length===3 && count(r.running.sessions) &&
    count(r.running.feed) && count(r.running.snapshot) && Array.isArray(r.checks) &&
    r.checks.length<=Object.keys(fiveChecks).length);
  const names=new Set<string>();
  for (const c of r.checks) {
    fiveRequire(c && known(fiveChecks,c.name) && known(levels,c.level) && !names.has(c.name));
    names.add(c.name);
    const timed=known(fiveFiles,c.name);
    fiveRequire(c.ageSec===undefined ? Object.keys(c).length===2 && (!timed || c.level==="alarm") :
      Object.keys(c).length===3 && timed && Number.isFinite(c.ageSec) && Math.abs(c.ageSec)<2**50);
  }
  const n=r.running;
  fiveRequire(stageNames.every(name=>names.has(name)) && names.has("sessionsFormat") &&
    r.checks.some(c=>c.name==="writerUnverified" && c.level==="warn") &&
    names.has("runningUnknown")===Object.values(n).includes(null) &&
    names.has("runningConsistency")===(n.sessions!==null && n.feed!==null) &&
    names.has("snapshotConsistency")===(n.sessions!==null && n.snapshot!==null && n.sessions!==n.snapshot) &&
    r.level===(r.checks.some(c=>c.level==="alarm") ? "alarm" : "warn"));
  return r;
}
type State = keyof typeof stateLabels;
type Reading = {at:number|null;items:number|null;fails:number|null};
type Previous = Reading & {status:"ok"|"nochange"|"error";at:number};
type Source = Reading & {
  name:string;type?:"page"|"feed"|"unknown";status:keyof typeof searchLabels;reason:string;
  cause?:keyof typeof failureHints|null;nextCheckAt?:number|null;previous?:Previous;
};
type Event = {
  name:string;kind:keyof typeof changes;at:number|null;diffCounts?:{added:number;removed:number}|null;
};
const queueCounts={running:"在跑",queued:"排队中",sending:"发送中",delivered:"已送到",paused:"已暂停",
  failed:"失败",dead:"待重投",cancelled:"已取消",unknown:"状态不明"};
const sessionCounts={running:"在跑",waiting:"等待中",queued:"排队中",active:"有活动",unverified:"尚未核实",
  idle:"空闲",failed:"异常",unknown:"状态不明"};
const probeCounts={sessionsRunning:"会话在跑",workersRunningAsof:"同刻在岗",workersRunning:"巡检时在岗",
  expired:"心跳过期",active:"近期活动",unmatched:"未匹配的活动",writers:"采集进程"};
type Amounts=Partial<Record<keyof typeof queueCounts | keyof typeof sessionCounts | keyof typeof probeCounts,number>>;
export type SnapshotRow = {name:string;key:string;state:State;at:number|null;reason:string;note:string;cycle:number|null;counts?:Amounts};
export type Search = {sources:Source[];events:Event[];pending:number|null;truncated:boolean};
type Check = {name:string;level:keyof typeof levels;age:number|null;estimated?:number|null;limit?:number|null};
type ReportLine = {
  key:keyof typeof lineNames;status:keyof typeof lineStates;fails:number|null;
  heartbeatAt:number|null;nextRetryAt:number|null;note:string;
};
type Transition = {name:string;before:State;after:State;at:number;reason:string};
export type Monitor = {
  scope:string|null;active:boolean;intervalSec:number;cycles:number;failures:number;
  lastAt:number|null;lastOkAt:number|null;recoveredAt:number|null;
};
export type Watch = {
  version:1;actionAllowed:false;liveDispatch:false;readAt:number;watching:boolean;
} & ({connected:false}|{
  connected:true;selection?:boolean;rows:SnapshotRow[];checks:Check[];lines?:ReportLine[];search:Search|null;history:Transition[];error:string;monitor:Monitor;
});

const stamp = (n:unknown)=>Number.isSafeInteger(n) && (n as number)>0 && (n as number)<8.64e15;
const optional = (v:unknown)=>v===null || stamp(v);
const count = (n:unknown)=>n===null || Number.isSafeInteger(n) && (n as number)>=0;
const text = (s:unknown)=>typeof s==="string" && s.length<=200;
const named = (s:unknown)=>text(s) && !!(s as string).trim();
const known = (map:object, s:unknown)=>typeof s==="string" && Object.hasOwn(map,s);

function amountsValid(row:SnapshotRow) {
  const nums=row.counts;
  if (nums===undefined) return true;
  const labels=row.key==="queue" ? queueCounts : row.key==="sessions" ? sessionCounts :
    row.key==="probe" ? probeCounts : undefined;
  if (!labels || !nums || typeof nums!=="object" || Array.isArray(nums) ||
      ["missing","invalid","interrupted"].includes(row.state)) return false;
  const entries=Object.entries(nums);
  if (!entries.length || !entries.every(([k,n])=>known(labels,k) && Number.isSafeInteger(n) && n>=0)) return false;
  if (row.key==="probe") return true;
  return entries.length===Object.keys(labels).length && entries.reduce((sum,[,n])=>sum+n,0)<=10000;
}

export function runningFigures(rows:SnapshotRow[]) {
  const figures=[];
  let difference="";
  for (const key of ["probe","sessions","queue"]) {
    const row=rows.find(r=>r.key===key);
    const counts=row?.counts;
    if (!row || !counts || !amountsValid(row)) continue;
    const parts:string[]=[];
    if (key==="probe") {
      const sessions=counts.sessionsRunning, workers=counts.workersRunningAsof;
      if (sessions!=null && workers!=null && row.at!==null && row.state!=="future") {
        const gap=sessions-workers;
        difference=!gap ? "同刻数字相同" : "会话比同刻在岗"+(gap>0?"多":"少")+" "+Math.abs(gap);
        parts.push("会话在跑 "+sessions+" · 同刻在岗 "+workers);
      } else if (sessions!=null) {
        parts.push("会话在跑 "+sessions+" · 同刻在岗数待核对");
      }
      const other=(["workersRunning","expired","active","unmatched","writers"] as const)
        .filter(k=>counts[k]!=null).map(k=>probeCounts[k]+" "+counts[k]);
      if (other.length) parts.push(other.join(" · "));
    } else {
      const labels=key==="sessions" ? sessionCounts : queueCounts;
      parts.push(Object.entries(labels).flatMap(([k,label])=>{
        const n=counts[k as keyof Amounts];
        return n || k==="running" ? [label+" "+n] : [];
      }).join(" · "));
    }
    if (parts.length) figures.push({row,parts});
  }
  return {figures,difference};
}

function sourceValid(item:Source, readAt:number) {
  if (!item || !named(item.name) || !known(searchLabels,item.status) || !text(item.reason) ||
      !optional(item.at) || !count(item.items) || !count(item.fails) ||
      item.type!==undefined && !["page","feed","unknown"].includes(item.type) ||
      item.nextCheckAt!==undefined && !optional(item.nextCheckAt) ||
      item.cause!=null && (item.status!=="error" || !known(failureHints,item.cause)) ||
      (item.status==="ok" || item.status==="nochange") && (item.at===null || item.at>readAt || item.fails))
    return false;
  const prev = item.previous;
  return prev===undefined || prev && ["ok","nochange","error"].includes(item.status) &&
    ["ok","nochange","error"].includes(prev.status) && stamp(prev.at) && item.at!==null &&
    prev.at<item.at && item.at<=readAt && count(prev.items) && count(prev.fails) && (!prev.fails || prev.status==="error");
}

function eventValid(event:Event) {
  if (!event || !text(event.name) || !known(changes,event.kind) || !optional(event.at)) return false;
  const diff=event.diffCounts;
  return diff==null || event.kind==="page_changed" && Number.isSafeInteger(diff.added) &&
    Number.isSafeInteger(diff.removed) && diff.added>=0 && diff.removed>=0 &&
    diff.added+diff.removed>0 && diff.added+diff.removed<=4000;
}

function linesValid(lines:ReportLine[]) {
  return Array.isArray(lines) && lines.length<=Object.keys(lineNames).length &&
    lines.every(line=>line && known(lineNames,line.key) && known(lineStates,line.status) &&
      count(line.fails) && optional(line.heartbeatAt) && text(line.note) &&
      (line.nextRetryAt===null || line.status==="BACKOFF" && stamp(line.nextRetryAt))) &&
    new Set(lines.map(line=>line.key)).size===lines.length;
}

function checkValid(c:Check) {
  return c && named(c.name) && known(levels,c.level) && (c.age===null || Number.isSafeInteger(c.age)) &&
    (c.limit==null || Number.isSafeInteger(c.limit) && c.limit>0) &&
    (c.estimated==null || Number.isFinite(c.estimated) && c.age!==null && c.age>=0 && c.estimated>=0 && c.estimated>=c.age-0.5);
}

export function checkEstimate(check:Check) {
  const {age,estimated,limit}=check;
  if (age==null || estimated==null || age<0) return "";
  const estimate = "推算至本次核对约 "+estimated+" 秒";
  if (limit==null) return estimate+"，时限未知。";
  return estimate+"，时限 "+limit+" 秒，"+(estimated>limit ? "推算已超限" : "推算未超限")+"。";
}

// The server supplies fixed, translated check names. Never infer a missing
// stage from another file's timestamp or from the top-level report status.
const stages = [
  ["会话","会话格式"], ["动态","会话和动态人数"], ["会话副本","副本同步"],
  ["总览快照","快照人数"], ["已发布快照",""],
] as const;
export function freshnessPath(checks:Check[]) {
  const path=stages.map(([name,consistency])=>{
    const matches=checks.filter(c=>c.name===name);
    const issue=checks.find(c=>c.name===consistency && c.level!=="ok");
    const check=matches.length===1 ? matches[0] : undefined;
    const status=!matches.length ? "未提供" : !check ? "记录重复" :
      check.age!==null && check.age<0 ? "时间在未来" :
      check.estimated!=null && check.limit!=null && check.estimated>check.limit ? "推算已超限" :
      check.level!=="ok" ? "巡检时"+levels[check.level] : issue ? "一致性待核对" :
      check.estimated==null ? "时间未知" : check.limit==null ? "时限未知" : "推算未超限";
    return {name,check,status,issue};
  });
  const rest=checks.filter(c=>!path.some(r=>r.name===c.name && r.check));
  return {path:path.some(r=>r.status!=="未提供") ? path : [],rest};
}

function monitorValid(m:Monitor, error:string) {
  return m && typeof m.active==="boolean" && m.intervalSec===30 &&
    (error && !m.active ? m.scope===null : typeof m.scope==="string" && /^[0-9a-f]{32}$/.test(m.scope)) &&
    Number.isSafeInteger(m.cycles) && Number.isSafeInteger(m.failures) && m.cycles>=m.failures && m.failures>=0 &&
    optional(m.lastAt) && optional(m.lastOkAt) && optional(m.recoveredAt) &&
    (m.cycles>0)===(m.lastAt!==null) && (!m.active || m.cycles>0) &&
    (m.cycles>m.failures)===(m.lastOkAt!==null) && (m.failures>0 || m.lastAt===m.lastOkAt) &&
    (m.recoveredAt===null || m.lastOkAt!==null && m.cycles>=2);
}

export function parseWatch(raw:unknown):Watch {
  const v = raw as Watch;
  if (v?.version!==1 || v.actionAllowed!==false || v.liveDispatch!==false || !stamp(v.readAt) ||
      typeof v.connected!=="boolean" || typeof v.watching!=="boolean" || (!v.connected && v.watching))
    throw Error("无法核对快照来源。");
  if (!v.connected) return v;
  if (!text(v.error) || !monitorValid(v.monitor,v.error) || !Array.isArray(v.rows) || v.rows.length>16 ||
    !v.rows.every(r=>r && named(r.name) && named(r.key) && known(stateLabels,r.state) && optional(r.at) && amountsValid(r) &&
      (r.state!=="current" || r.at!==null && r.at<=v.readAt) && optional(r.cycle) && text(r.reason) && text(r.note)) ||
    new Set(v.rows.map(r=>r.key)).size!==v.rows.length ||
    !Array.isArray(v.checks) || v.checks.length>256 || !v.checks.every(checkValid) ||
    v.lines!==undefined && !linesValid(v.lines) ||
    !Array.isArray(v.history) || v.history.length>80 || !v.history.every(h=>h && named(h.name) &&
      known(stateLabels,h.before) && known(stateLabels,h.after) && stamp(h.at) && text(h.reason)))
    throw Error("快照检查记录不完整。");
  const s = v.search;
  if (v.monitor.active && !v.watching || v.error && (v.rows.length || v.checks.length ||
      v.lines?.length || v.history.length || s!==null || v.monitor.active && v.selection))
    throw Error("目录中断，无法核对上次的巡检结果。");
  if (s!==null && (!s || !Array.isArray(s.sources) || s.sources.length>1000 ||
    !s.sources.every(item=>sourceValid(item,v.readAt)) ||
    !Array.isArray(s.events) || s.events.length>100 || !s.events.every(eventValid) || !count(s.pending) || typeof s.truncated!=="boolean"))
    throw Error("搜查记录不完整。");
  return v;
}

export const timeLabel = (ms:number)=>new Date(ms).toLocaleString("zh-CN",{hour12:false});

export function ageLabel(seconds:number) {
  if (seconds<0) return "时间在未来";
  if (seconds<60) return seconds+" 秒";
  if (seconds<3600) return Math.floor(seconds/60)+" 分 "+seconds%60+" 秒";
  if (seconds<86400) return Math.floor(seconds/3600)+" 小时 "+Math.floor(seconds%3600/60)+" 分";
  return Math.floor(seconds/86400)+" 天 "+Math.floor(seconds%86400/3600)+" 小时";
}

export function elapsed(at:number|null, readAt:number) {
  if (at===null) return "未提供可核对的时间";
  return timeLabel(at)+"　"+(readAt<at?"记录时间在未来":"距核对时 "+ageLabel(Math.floor((readAt-at)/1000)));
}

export function comparison(before:number|null|undefined, after:number|null) {
  if (before==null) return after===null ? "" : String(after);
  return before+" → "+(after===null ? "未知" : after);
}

export function eventSummary(events:Event[]) {
  return (Object.keys(changes) as Event["kind"][]).map(kind=>{
    const amount = events.filter(e=>e.kind===kind).length;
    return amount ? changes[kind]+" "+amount+" 条" : "";
  }).filter(Boolean).join("，");
}
