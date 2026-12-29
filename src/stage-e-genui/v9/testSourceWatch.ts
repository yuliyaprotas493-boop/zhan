import { ageLabel, elapsed, eventSummary, parseWatch, type Search } from "./sourceWatch.ts";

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
check(parseWatch({...full,monitor:{...monitor,scope:null},error:"目录不可读",rows:[],history:[],search:null}).connected);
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
console.log("数据新鲜度与实时搜查界面数据测试通过");
