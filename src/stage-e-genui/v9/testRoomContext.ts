import { command, contextRows, detail, excerptUsage, measured, type ContextRow } from "./roomContext.ts";

function check(ok:boolean,why:string) {
  if (!ok) throw new Error(why);
}
function refused(work:()=>unknown) {
  try {work();} catch {return;}
  throw new Error("错误的记录未经校验");
}
const room=crypto.randomUUID();
const state={n:0,auto:false,threshold:75,settled:0,active:0,activeJob:0};
const reading={job:8,turn:3,at:123456,name:"甲",model:"本地",prompt:3000,completion:72,window:4096};
const row:ContextRow={room,state,reading,revision:4,busy:false,can:true,pending:true,linked:false,archived:false,
  reason:"",progress:"",updated:123460};
const base={version:1,actionAllowed:false,session:crypto.randomUUID()};
const page={...base,row,current:null,events:[],warning:""};
check(contextRows({...base,rows:[row]})[0]===row,"读取已确认的用量");
check(measured(reading)==="75%（3072 / 4096 词元）","精确提醒线");
check(measured({...reading,prompt:2999}).startsWith("74.9%"),"不得四舍五入至提醒线");
check(measured({...reading,window:undefined})==="3072 词元","窗口未知不伪造占比");
check(measured(null)==="","没有模型回复");
check(excerptUsage({})==="","旧读数不推测摘录状态");
check(excerptUsage({excerptUsed:false})==="这次没有带入摘录。","未采用时无虚构收益");
check(excerptUsage({excerptUsed:true})==="这次带入了摘录。","兼容未记录字节差的回复");
check(excerptUsage({excerptUsed:false,excerptSkip:"no_saving"}).includes("已保留原文"),"原文更短时不额外发送摘录");
check(excerptUsage({excerptUsed:true,excerptAdded:2,excerptDeltaBytes:200}).includes("补入了 2 条"),"增加开销说明补入原因");
for (const [delta,phrase] of [[-38,"节省 38 字节"],[0,"大小不变"],[19,"增加 19 字节"]] as const) {
  const r={...reading,excerptUsed:true,excerptDeltaBytes:delta};
  const valid=detail({...page,row:{...row,reading:r}},room).row.reading!;
  check(excerptUsage(valid).includes(phrase) && measured(valid)===measured(reading),"摘录字节差独立于实测词元");
}
const result=detail(page,room);
const approve=command(result,"approve");
check(approve.room===room && approve.session===base.session && approve.job===8 && approve.revision===4 &&
  approve.n===0 && !("reading" in approve),"绑定话题、会话和版本，不回传前文");
const policy=command(result,"policy",{auto:true,threshold:1});
check(policy.auto===true && policy.threshold===1,"自动压缩低线");
for (const threshold of [-1,0,0.3,101,NaN]) refused(()=>command(result,"policy",{auto:true,threshold}));
for (const bad of [{job:0},{prompt:-5},{prompt:2999},{completion:0},{window:undefined},{window:3010},{turn:5}])
  refused(()=>detail({...page,row:{...row,reading:{...reading,...bad}}},room));
for (const bad of [{excerptUsed:1},{excerptDeltaBytes:0},{excerptUsed:false,excerptDeltaBytes:-1},
  {excerptUsed:true,excerptSkip:"no_saving"},{excerptUsed:false,excerptSkip:"missing"},
  {excerptUsed:false,excerptAdded:1},{excerptUsed:true,excerptAdded:-1},{excerptUsed:true,excerptAdded:1.5},
  {excerptUsed:true,excerptDeltaBytes:1.5},{excerptUsed:true,excerptDeltaBytes:2**53}])
  refused(()=>detail({...page,row:{...row,reading:{...reading,...bad}}},room));
refused(()=>contextRows({...base,rows:[row,row]}));
refused(()=>detail(page,crypto.randomUUID()));
refused(()=>detail({...page,actionAllowed:true},room));
refused(()=>detail({...page,current:{rounds:[]}},room));
const compacted={...page,row:{...row,pending:false,state:{...state,n:1,active:1,activeJob:8,settled:8}},
  events:[{n:1,op:"approve",at:123480,reading,threshold:75,auto:false,turns:[3]}],
  current:{rounds:[{turn:3,lines:[{name:"我",text:"原文",clipped:false},{name:"甲",text:"回复",clipped:true}]}]}};
check(detail(compacted,room).current?.rounds[0].lines[1].clipped===true,"逐字摘录保留裁剪标识");
refused(()=>detail({...compacted,current:{rounds:[...compacted.current.rounds,...compacted.current.rounds]}},room));
const withTail=(tail:unknown,clipped=true)=>({...compacted,current:{rounds:[{turn:3,lines:[
  {name:"我",text:"开头",tail,clipped},{name:"甲",text:"简短的回复",clipped:false}]}]}});
check(detail(withTail("最后修正"),room).current?.rounds[0].lines[0].tail==="最后修正","保留末尾更正");
refused(()=>detail(withTail("修正",false),room));
refused(()=>detail(withTail(1),room));
console.log("上下文水位与最新证据校验通过");
