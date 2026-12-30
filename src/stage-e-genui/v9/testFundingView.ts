import {parseFunding,prepareLedger,sourceInfo} from "./fundingView.ts";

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
  {...data,connected:false},{...data,readAt:-1},{...data,cost:{...cost,state:"snapshot",at:at+1}},
  {...data,quota:{...quota,state:"snapshot"}},{...data,cost:{...cost,state:"failed"}},
  {...data,cost:{...cost,at:NaN}},{...data,cost:{...cost,groups:[{title:"费用",rows:[{...row,value:false}]}]}}]) {
  let rejected=false;
  try {parseFunding(invalid);} catch {rejected=true;}
  if (!rejected) throw Error("异常快照应拒绝");
}

async function rejects(fn:()=>unknown) {
  try {await fn();} catch {return;}
  throw Error("异常明细应拒绝");
}
const name="cost-ledger.jsonl";
const source=[
  "# local test","",JSON.stringify({who:"甲",model:"mini",costUsd:.25,channel:"metered",note:"NEVER-NOTE",
         ts:"2026-12-20T12:00:00Z",taskId:"NEVER-TASK"}),
  JSON.stringify({who:"甲",model:"private/path",costUsd:-.5,channel:"NEVER-CHANNEL"}),
  JSON.stringify({who:"private",costUsd:0,model:"AKIAEXAMPLE",ts:"NEVER-TIMESTAMP"}),
  JSON.stringify({kind:"initial-snapshot",countInTotals:true,sourceCostUsd:12,sessionId:"NEVER-SESSION"}),
  JSON.stringify({estimatedCostUsd:11}),
  JSON.stringify({who:"甲",currency:"CNY",costUsd:5}),
  '{"costUsd":1,"cost\\u0055sd":3}',
  '{"costUsd":false}','{"costUsd":0.5,"sourceCostUsd":0.5}',"invalid",
  '{"costUsd":3,"costKnown":true,"spanId":"NEVER-RECEIPT"}',
  '{"costUsd":3,"kind":"ccusage-daily-estimate"}',
  '{"costUsd":3,"schema":"cost-ledger/v1"}',
  ...["signature","SessionKey","github_pat_TEST","12345678","NEVER@email.invalid"].map(who=>JSON.stringify({who,costUsd:1}))
].join("\r\n");
const payload=await prepareLedger(new File([source],name));
const bytes=Uint8Array.from(atob(payload.data),s=>s.charCodeAt(0));
const safe=new TextDecoder().decode(bytes);
if (payload.size!==bytes.length || /NEVER|private|AKIA|session|signature|12345678|github_pat|note|taskId/i.test(safe))
  throw Error("泄露了无关字段");
const lines=JSON.parse(safe).lines;
if (lines[0].line!==3 || lines[0].who!=="甲" || lines[1].costUsd!==-.5 ||
    lines.map((l:{kind:string})=>l.kind).join()!==
    "named,named,hidden,excluded,excluded,invalid,invalid,invalid,invalid,invalid,invalid,invalid,invalid,hidden,hidden,hidden,hidden,hidden")
  throw Error("错误归属了账本计价或估算");
for (const file of [new File([source],"wrong.jsonl"),new File([new Uint8Array(700*1024+1)],name),
     new File(["{}\n".repeat(1025)],name),new File([new Uint8Array([255])],name)])
  await rejects(()=>prepareLedger(file));
const entry={line:1,person:0,credit:true,amount:"USD -0.5",channel:"订阅套餐",model:"mini",at};
const ledger={sha256:payload.sha256,checks:[row,row],people:[row],entries:[entry]};
parseFunding({...data,ledger},payload.sha256);
await rejects(()=>parseFunding({...data,ledger}));
await rejects(()=>parseFunding({...data,ledger},"0".repeat(64)));
for (const entries of [[entry,entry],[{...entry,person:1}],[{...entry,amount:"CNY -0.5"}],[{...entry,credit:false}]])
  await rejects(()=>parseFunding({...data,ledger:{...ledger,entries}},payload.sha256));
