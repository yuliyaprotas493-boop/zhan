import {parseFunding,sourceInfo} from "./fundingView.ts";

const at=Date.UTC(2026,11,20);
const row={name:"中转余额",value:"USD 0",note:"历史余额",at};
const cost={state:"historical",at,groups:[{title:"中转与用量",rows:[row]}]};
const quota={state:"failed",at:null,groups:[]};
const data={version:1,actionAllowed:false,connected:true,readAt:at,quota,cost};

const parsed=parseFunding(data);
if (!parsed.connected || !sourceInfo(parsed.cost).includes("历史") || !sourceInfo(parsed.quota).includes("失败")
    || parsed.cost.groups[0].rows[0].value!=="USD 0") throw Error("未保留历史、失败或零金额");
if (parseFunding({version:1,actionAllowed:false,connected:false,readAt:at}).connected) throw Error("未连接误报");
for (const invalid of [null,{}, {...data,actionAllowed:true},{...data,cost:null},
  {...data,quota:{...quota,state:"snapshot"}},{...data,cost:{...cost,state:"failed"}},
  {...data,cost:{...cost,at:NaN}},{...data,cost:{...cost,groups:[{title:"费用",rows:[{...row,value:false}]}]}}]) {
  let rejected=false;
  try {parseFunding(invalid);} catch {rejected=true;}
  if (!rejected) throw Error("异常快照应拒绝");
}
