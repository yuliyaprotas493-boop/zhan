import {names,parseQuota,requirement} from "./subscriptionQuota.ts";
const at=Date.UTC(2026,11,30);
const row={name:"5 小时",value:"剩余 0%",note:"重置时间",at:at+20000};
const item={source:"minimax",status:"ok",checkedAt:at-100,expiresAt:at+20000,rows:[row]};
const view={version:1,actionAllowed:false,liveDispatch:false,readAt:at,
  allowed:["minimax","glm-cn"],running:null,readings:[item],revision:"f".repeat(32)};
const read={action:"read",source:"minimax",expected:"b".repeat(32)} as const;
const empty={...view,readings:[]};
if (parseQuota(view,read).readings[0].rows[0].value!=="剩余 0%") throw Error("零额度丢失");
parseQuota({...empty,allowed:[]});
parseQuota({...empty,running:"glm-cn"});
parseQuota(empty,{...read,action:"clear"});
for(const source of names) if(!requirement(source) && source!=="zcode") throw Error("未说明授权范围");
for(const status of ["denied","limited","expired","unavailable","pending_registration","read_failed","timeout"])
  parseQuota({...view,readings:[{...item,status,rows:[],expiresAt:null}]},read);
function rejected(run:()=>unknown) {
  try {run();} catch {return;}
  throw Error("来源、授权或读数不符时应拒绝");
}
for(const bad of [null,{...view,actionAllowed:true},{...view,liveDispatch:true},{...view,allowed:["zcode"]},
  {...view,allowed:["minimax","minimax"]},{...view,readings:[item,item]},{...view,running:"minimax"},
  {...view,running:"glm"},{...view,revision:""}]) rejected(()=>parseQuota(bad));
for(const bad of [{status:"denied"},{status:"expired",expiresAt:null},{rows:[]},{checkedAt:at+1},
  {expiresAt:at},{expiresAt:at+900001},{source:"glm"},{rows:[{...row,at:at-1}]},{rows:[{...row,value:0}]}])
  rejected(()=>parseQuota({...view,readings:[{...item,...bad}]}));
rejected(()=>parseQuota(view,{...read,source:"glm-cn"}));
rejected(()=>parseQuota(view,{...read,expected:view.revision}));
rejected(()=>parseQuota(view,{...read,action:"clear"}));
rejected(()=>parseQuota(empty,read));
console.log("PASS 订阅平台授权、窗口过期、刷新来源与未通时隐藏读数");
