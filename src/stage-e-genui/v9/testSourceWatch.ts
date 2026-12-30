import { ageLabel, checkEstimate, comparison, elapsed, eventSummary, failureHints, freshnessPath, parseWatch, type Search } from "./sourceWatch.ts";

function check(value:unknown) {
  if (!value) throw Error("数据新鲜度校验失败");
}
function reject(raw:unknown) {
  try { parseWatch(raw); } catch { return; }
  throw Error("错误接受了不可核对的记录");
}

const at=1700000000123;
check(ageLabel(-1)==="时间在未来");
check(ageLabel(0)==="0 秒");
check(ageLabel(119)==="1 分 59 秒");
check(ageLabel(7201)==="2 小时 0 分");
check(ageLabel(86401)==="1 天 0 小时");
check(elapsed(null,at)==="未提供可核对的时间");
check(elapsed(at,at+121999).endsWith("距核对时 2 分 1 秒"));
check(elapsed(at+1,at).endsWith("记录时间在未来"));

const search:Search={
  pending:1,truncated:false,
  sources:[{name:"公开更新",status:"ok",at,items:0,fails:0,reason:""}],
  events:[
    {name:"公开更新",kind:"new_entry",at},
    {name:"",kind:"page_changed",at:null},
    {name:"公开更新",kind:"hub_push",at},
    {name:"公开更新",kind:"new_entry",at},
  ],
};
check(eventSummary(search.events)==="新增条目 2 条，页面变化 1 条，收到推送 1 条");
check(eventSummary([])==="");

const empty={version:1,actionAllowed:false,liveDispatch:false,readAt:at,watching:false,connected:false};
const row={key:"search",name:"实时搜查",state:"current",at,reason:"",note:"",cycle:null};
const change={name:"费用",before:"interrupted",after:"current",at,reason:""};
const monitor={active:false,scope:"a".repeat(32),intervalSec:30,cycles:0,failures:0,
  lastAt:null,lastOkAt:null,recoveredAt:null};
const full={...empty,connected:true,watching:true,rows:[row],checks:[{name:"快照循环",level:"warn",age:120}],
  history:[change],error:"",search,monitor};
check(!parseWatch(empty).connected);
check(parseWatch(full).connected);
const recovered={...monitor,active:true,lastAt:at,lastOkAt:at,cycles:3,recoveredAt:at};
check(parseWatch({...full,monitor:recovered}).connected);
check(parseWatch({...full,monitor:{...recovered,failures:1,cycles:4}}).connected);
const unavailable={...full,monitor:{...monitor,scope:null},error:"目录不可读",rows:[],checks:[],history:[],search:null};
check(parseWatch(unavailable).connected);
const waiting={...unavailable,monitor:{...recovered,cycles:4,failures:1}};
check(parseWatch(waiting).connected);
for (const delta of [{checks:full.checks},{rows:full.rows},{history:full.history},{search}, {selection:true},
  {watching:false},{monitor:{...waiting.monitor,scope:null}}]) reject({...waiting,...delta});
for(const delta of [{scope:null},{active:1},{intervalSec:1},{cycles:0},{lastAt:null},
  {failures:4},{cycles:-1},{recoveredAt:"yesterday"},{lastOkAt:null},{scope:"/私人目录"}])
  reject({...full,monitor:{...recovered,...delta}});
check(parseWatch({...full,search:null,rows:[{...row,state:"unknown",at:null}]}).connected);
reject({...empty,watching:true});
for(const delta of [
  {version:2},{liveDispatch:true},{actionAllowed:true},{readAt:0},
  {monitor:null},{monitor:{...monitor,active:true}},{error:"目录不可读"},
  {rows:[row,row]},{rows:[{...row,state:"constructor"}]},{rows:[{...row,at:null}]},
  {rows:[{...row,at:at+1}]},{checks:[{name:"未知",level:"__proto__",age:null}]},
  {history:[{...change,before:"ok"}]},{history:Array(81).fill(change)},
  {search:{...search,pending:-1}},{search:{...search,events:[{...search.events[0],kind:"unknownEvent"}]}},
  {search:{...search,sources:[{...search.sources[0],items:-1}]}},
  {search:{...search,sources:[{...search.sources[0],at:null}]}},
  {search:{...search,sources:[{...search.sources[0],at:at+1}]}},
  {search:{...search,sources:[{...search.sources[0],fails:1}]}},
]) reject({...full,...delta});
check(comparison(undefined,0)==="0");
check(comparison(0,2)==="0 → 2");
check(comparison(3,null)==="3 → 未知");
check(comparison(null,null)==="");
check(failureHints.rate.includes("请求过于频繁"));
const previous={at:at-30000,status:"ok",items:3,fails:0};
const source={...search.sources[0],type:"feed",items:5,status:"error",cause:"rate",nextCheckAt:at+60000,fails:1,previous};
const page={...search.events[1],diffCounts:{added:2,removed:1}};
const detail={...search,sources:[source],events:[page]};
check(parseWatch({...full,search:detail}).connected);
for (const delta of [
  {previous:null},{previous:{...previous,at}},{previous:{...previous,fails:1}},
  {previous:{...previous,status:"unknown"}},{previous:{...previous,items:-1}},
  {cause:"HTTP 403 account"},{cause:"__proto__"},{status:"ok",fails:0},{type:"/local"},
  {nextCheckAt:"tomorrow"},{at:at+1},
]) reject({...full,search:{...detail,sources:[{...source,...delta}]}});
for (const delta of [
  {kind:"new_entry"},{diffCounts:{added:null,removed:1}},{diffCounts:{added:0,removed:0}},
  {diffCounts:{added:2,removed:-1}},{diffCounts:{added:4001,removed:0}},{diffCounts:"-PRIVATE"},
]) reject({...full,search:{...detail,events:[{...page,...delta}]}});
const line={key:"sse",status:"BACKOFF",fails:1,heartbeatAt:at-2000,nextRetryAt:at+75000,note:"心跳停止"};
const segment={name:"会话",level:"ok" as const,age:90,estimated:150.1,limit:120};
const timed=["会话","动态","会话副本","总览快照","已发布快照"].map(name=>({...segment,name,estimated:120}));
const ordered=freshnessPath(timed.slice().reverse());
check(ordered.path.length===5 && ordered.path.every((r,i)=>r.name===timed[i].name && r.status==="推算未超限"));
check(freshnessPath([segment]).path[0].status==="推算已超限");
check(freshnessPath([segment]).path.slice(1).every(r=>r.status==="未提供"));
check(freshnessPath([segment,segment]).path[0].status==="记录重复");
check(freshnessPath([{...segment,age:-1,estimated:null}]).path[0].status==="时间在未来");
check(freshnessPath([{...segment,estimated:null}]).path[0].status==="时间未知");
check(freshnessPath([{...segment,limit:null}]).path[0].status==="时限未知");
const mismatch={name:"会话和动态人数",level:"alarm" as const,age:null};
const flagged=freshnessPath([...timed,mismatch]);
check(flagged.path[1].status==="一致性待核对" && flagged.rest[0]===mismatch);
check(parseWatch({...full,lines:[line],checks:[segment]}).connected);
check(checkEstimate(segment).includes("推算已超限"));
check(checkEstimate({...segment,estimated:120}).includes("推算未超限"));
check(checkEstimate({...segment,limit:null}).includes("时限未知"));
check(!checkEstimate({...segment,estimated:null}));
for (const delta of [{key:"constructor"},{status:"__proto__"},{status:"ok"},{heartbeatAt:0},{note:3},
  {nextRetryAt:"tomorrow"},{fails:-1}]) reject({...full,lines:[{...line,...delta}]});
reject({...full,lines:[line,line]});
for (const delta of [{age:null},{age:Infinity},{age:-1},{estimated:0},{estimated:NaN},{limit:true},{limit:0}])
  reject({...full,checks:[{...segment,...delta}]});
console.log("数据新鲜度与实时搜查界面数据测试通过");
